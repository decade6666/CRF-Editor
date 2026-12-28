"""C8 render-free immutable ``system-recovery-protection-v1`` protection sets.

The protection set is a faithful SQLite backup plus referenced project logos,
organization logos and existing formal originals, indexed by a canonical private
manifest. It never calls the normal full-backup run/catalog/exchange pipeline.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import AppConfig
from src.utils import readonly_uri
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_inventory import BackupStopped, CaptureDeadline, capture_inventory
from src.services.system_backup_types import MAX_DB_BYTES, MAX_FILES, MAX_MANIFEST_BYTES, MAX_SET_BYTES, BackupLimits
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_generation import read_marker
from src.services.system_recovery_control import probe_control
from src.services.system_recovery_storage import (
    RecoveryLayout,
    WorkGuard,
    _guard_from,
    _cancelled,
    copy_file_verified,
    fsync_directory,
    hash_file_stream,
    hash_file_verified,
    read_private_bytes,
    scan_tree,
    sidecar_directory,
    write_immutable_file,
)
from src.services.system_recovery_types import (
    GenerationRecord,
    GenerationSnapshot,
    InstallRecord,
    canonical_bytes,
    is_hex_id,
)

PROTECTION_FORMAT = "system-recovery-protection-v1"
_HEX32 = re.compile(r"[0-9a-f]{32}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_HISTORY_FILE = re.compile(r"(ecrf\.docx|acrf\.docx|logo\.bitmap)\Z")
_SAFE_NAME = re.compile(r"[A-Za-z0-9._-]{1,255}\Z")


@dataclass(frozen=True)
class ProtectionDescriptor:
    protection_id: str
    request_id: str
    manifest_sha256: str
    database_bytes: int
    file_count: int
    total_bytes: int
    stored_bytes: int


def _integrity(detail: str = "保护集校验失败") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 422)


def _storage(detail: str = "保护集存储不可安全使用") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, detail, 500)


def _absolute(value: str | Path) -> Path:
    return Path(os.path.abspath(str(value)))


def configured_installation_id(config: AppConfig) -> str:
    return hashlib.sha256(_absolute(config.system_backup_root).as_posix().encode("utf-8")).hexdigest()[:32]


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_path(config: AppConfig, protection_id: str) -> Path:
    if not is_hex_id(protection_id, 32):
        raise _integrity("保护集标识不合法")
    return _absolute(config.system_backup_root) / "recovery" / "protection" / f"{protection_id}.json"


def protection_artifact_paths(config: AppConfig, layout: RecoveryLayout, protection_id: str) -> tuple[Path, ...]:
    """Enumerate the eight fixed protection paths without touching the filesystem."""
    paths = [
        _manifest_path(config, protection_id),
        layout.db.artifact_path("protection", protection_id),
        *(
            layout.db.artifact_path("protection", protection_id, companion=companion)
            for companion in ("-wal", "-shm", "-journal")
        ),
        *(
            layout.spec(kind).artifact_path("protection", protection_id)
            for kind in ("logos", "organization_logos", "history_objects")
        ),
    ]
    if len(paths) != 8 or len(set(paths)) != 8:
        raise _storage("保护集产物路径不唯一")
    return tuple(paths)


def require_protection_artifacts_absent(
    config: AppConfig,
    layout: RecoveryLayout,
    protection_id: str,
    *,
    guard: WorkGuard | None = None,
) -> None:
    """Fail closed unless all eight fixed protection paths are lstat-absent."""
    active = guard or WorkGuard()
    active.check()
    for path in protection_artifact_paths(config, layout, protection_id):
        active.check()
        try:
            os.lstat(path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise _storage("保护集路径不可安全确认") from exc
        raise _storage("保护集产物已存在，拒绝覆盖")


def _validate_relative_kind(logical_name: object) -> str:
    if not isinstance(logical_name, str) or not logical_name or "\\" in logical_name:
        raise _integrity("保护集文件逻辑名不合法")
    if logical_name.startswith("logos/"):
        name = logical_name[len("logos/") :]
        if "/" in name or not _SAFE_NAME.fullmatch(name) or name in {".", ".."}:
            raise _integrity("项目 Logo 名称不合法")
        return "logos"
    if logical_name.startswith("organization-logos/"):
        name = logical_name[len("organization-logos/") :]
        if "/" in name or not _SAFE_NAME.fullmatch(name) or name in {".", ".."}:
            raise _integrity("机构 Logo 名称不合法")
        return "organization_logos"
    if logical_name.startswith("history/objects/"):
        rest = logical_name[len("history/objects/") :]
        parts = rest.split("/")
        if len(parts) != 2 or not is_hex_id(parts[0], 32) or not _HISTORY_FILE.fullmatch(parts[1]):
            raise _integrity("历史原件逻辑名不合法")
        return "history_objects"
    raise _integrity("保护集包含未知逻辑命名空间")


def _relative_for_logical(logical_name: str) -> tuple[str, str]:
    kind = _validate_relative_kind(logical_name)
    if kind in {"logos", "organization_logos"}:
        return kind, logical_name.split("/", 1)[1]
    return kind, logical_name[len("history/objects/") :]


def _read_trusted_anchor(
    config: AppConfig, guard: WorkGuard | None = None
) -> tuple[InstallRecord, GenerationRecord, GenerationSnapshot]:
    """Read independently verified install/control/marker anchors (read-only)."""
    if guard is not None:
        guard.check()
    try:
        probe = probe_control(config)
        marker = read_marker(config)
    except SystemRecoveryError as exc:
        raise _integrity("恢复安装锚点不可用") from exc
    if (
        not probe.present
        or probe.install is None
        or probe.install.state != "initialized"
        or probe.generation is None
        or marker is None
    ):
        raise _integrity("恢复安装尚未初始化")
    install = probe.install
    generation = probe.generation
    if not is_hex_id(install.installation_id, 32) or not is_hex_id(install.control_id, 32):
        raise _integrity("恢复安装身份不合法")
    if not is_hex_id(generation.active_generation, 64) or type(generation.active_counter) is not int:
        raise _integrity("恢复代际状态不合法")
    if generation.active_counter < 0:
        raise _integrity("恢复代际计数不合法")
    if (
        marker.installation_id != install.installation_id
        or marker.control_id != install.control_id
        or marker.fence_counter != generation.active_counter
    ):
        raise _integrity("恢复安装锚点身份不一致")
    if generation.prepared_generation is not None:
        if (
            not is_hex_id(generation.prepared_generation, 64)
            or type(generation.prepared_counter) is not int
            or generation.prepared_counter != generation.active_counter + 1
            or generation.prepared_generation == generation.active_generation
        ):
            raise _integrity("恢复代际准备记录不完整")
    snapshot = GenerationSnapshot(
        installation_id=install.installation_id,
        control_id=install.control_id,
        counter=int(generation.active_counter),
        generation=generation.active_generation,
    )
    return install, generation, snapshot


def _coherent_snapshot(config: AppConfig, snapshot: GenerationSnapshot, guard: WorkGuard | None = None) -> None:
    if not isinstance(snapshot, GenerationSnapshot):
        raise _integrity("恢复代际快照不合法")
    if not is_hex_id(snapshot.installation_id, 32) or not is_hex_id(snapshot.control_id, 32):
        raise _integrity("恢复代际身份不合法")
    if not isinstance(snapshot.generation, str) or not _HEX64.fullmatch(snapshot.generation):
        raise _integrity("恢复代际标识不合法")
    if type(snapshot.counter) is not int or snapshot.counter < 0:
        raise _integrity("恢复代际计数不合法")
    if guard is not None:
        guard.check()
    _install, _generation, trusted = _read_trusted_anchor(config, guard)
    if snapshot != trusted:
        raise _integrity("恢复代际快照与当前安装不一致")


def current_trusted_snapshot(config: AppConfig, guard: WorkGuard | None = None) -> GenerationSnapshot:
    """Read the current trusted active generation snapshot from control+marker."""
    _install, _generation, snapshot = _read_trusted_anchor(config, guard)
    return snapshot


def _validate_manifest_structure(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _integrity("保护集清单结构不合法")
    expected = {
        "format",
        "protection_id",
        "request_id",
        "created_at",
        "provenance",
        "database",
        "files",
        "projects",
    }
    if set(value) != expected:
        raise _integrity("保护集清单字段不合法")
    if value["format"] != PROTECTION_FORMAT:
        raise _integrity("保护集清单格式不受支持")
    if not is_hex_id(value["protection_id"], 32) or not is_hex_id(value["request_id"], 32):
        raise _integrity("保护集标识不合法")
    if not isinstance(value["created_at"], str) or not value["created_at"]:
        raise _integrity("保护集时间不合法")
    prov = value["provenance"]
    if not isinstance(prov, dict):
        raise _integrity("保护集来源信息不合法")
    prov_keys = {
        "configured_installation_id",
        "installation_id",
        "control_id",
        "counter",
        "generation",
        "app_version",
        "schema_fingerprint",
    }
    if set(prov) != prov_keys:
        raise _integrity("保护集来源字段不合法")
    if not is_hex_id(prov["configured_installation_id"], 32):
        raise _integrity("配置安装标识不合法")
    if not is_hex_id(prov["installation_id"], 32) or not is_hex_id(prov["control_id"], 32):
        raise _integrity("安装标识不合法")
    if type(prov["counter"]) is not int or not 0 <= prov["counter"] <= (1 << 63) - 1:
        raise _integrity("代际计数不合法")
    if not isinstance(prov["generation"], str) or not _HEX64.fullmatch(prov["generation"]):
        raise _integrity("代际标识不合法")
    if not isinstance(prov["app_version"], str) or not prov["app_version"]:
        raise _integrity("应用版本不合法")
    if not isinstance(prov["schema_fingerprint"], str) or not _HEX64.fullmatch(prov["schema_fingerprint"]):
        raise _integrity("模式指纹不合法")
    database = value["database"]
    if not isinstance(database, dict) or set(database) != {"logical_name", "sha256", "bytes"}:
        raise _integrity("保护集数据库信息不合法")
    if database["logical_name"] != "database/main.sqlite3":
        raise _integrity("保护集数据库逻辑名不合法")
    if not isinstance(database["sha256"], str) or not _HEX64.fullmatch(database["sha256"]):
        raise _integrity("保护集数据库摘要不合法")
    if type(database["bytes"]) is not int or not 0 < database["bytes"] <= MAX_DB_BYTES:
        raise _integrity("保护集数据库大小不合法")
    files = value["files"]
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise _integrity("保护集文件列表不合法")
    seen: set[str] = set()
    previous = ""
    total = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {"logical_name", "byte_count", "sha256"}:
            raise _integrity("保护集文件项不合法")
        logical = item["logical_name"]
        _validate_relative_kind(logical)
        if logical in seen or (previous and logical <= previous):
            raise _integrity("保护集文件列表未排序或重复")
        seen.add(logical)
        previous = logical
        if type(item["byte_count"]) is not int or item["byte_count"] < 0:
            raise _integrity("保护集文件大小不合法")
        if not isinstance(item["sha256"], str) or not _HEX64.fullmatch(item["sha256"]):
            raise _integrity("保护集文件摘要不合法")
        total += item["byte_count"]
    if total > MAX_SET_BYTES or database["bytes"] + total > MAX_SET_BYTES:
        raise _integrity("保护集负载超出上限")
    projects = value["projects"]
    if not isinstance(projects, list) or len(projects) > 100000:
        raise _integrity("保护集项目列表不合法")
    previous_pid = 0
    for item in projects:
        if not isinstance(item, dict) or set(item) != {"project_id", "deleted", "incarnation", "revision"}:
            raise _integrity("保护集项目项不合法")
        pid = item["project_id"]
        if type(pid) is not int or pid <= previous_pid or pid > (1 << 63) - 1:
            raise _integrity("保护集项目标识不合法")
        previous_pid = pid
        if type(item["deleted"]) is not bool:
            raise _integrity("保护集项目删除标记不合法")
        if not isinstance(item["incarnation"], str) or not _HEX32.fullmatch(item["incarnation"]):
            raise _integrity("保护集项目设计身份不合法")
        if type(item["revision"]) is not int or not 0 <= item["revision"] <= (1 << 63) - 1:
            raise _integrity("保护集项目修订号不合法")
    return value


def _parse_manifest_bytes(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_MANIFEST_BYTES:
        raise _integrity("保护集清单超出大小上限")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _integrity("保护集清单不是合法 JSON") from exc
    if raw != canonical_bytes(value):
        raise _integrity("保护集清单不是规范编码")
    return _validate_manifest_structure(value)


def _source_files_from_manifest(manifest: dict[str, Any], layout, config: AppConfig):
    from src.services.system_recovery_verify import VerifiedFile, VerifiedSource

    protection_id = manifest["protection_id"]
    source_files: dict[str, VerifiedFile] = {}
    db_path = layout.db.artifact_path("protection", protection_id)
    source_files["database/main.sqlite3"] = VerifiedFile(
        logical_name="database/main.sqlite3",
        source_path=db_path,
        byte_count=manifest["database"]["bytes"],
        sha256=manifest["database"]["sha256"],
        namespace="database",
    )
    for item in manifest["files"]:
        logical = item["logical_name"]
        kind, relative = _relative_for_logical(logical)
        spec = layout.spec(kind)
        artifact_dir = spec.artifact_path("protection", protection_id)
        source_files[logical] = VerifiedFile(
            logical_name=logical,
            source_path=artifact_dir / relative,
            byte_count=item["byte_count"],
            sha256=item["sha256"],
            namespace=kind,
        )
    prov = manifest["provenance"]
    return VerifiedSource(
        kind="protection",
        source_id=protection_id,
        manifest_sha256="",
        app_version=prov["app_version"],
        schema_fingerprint=prov["schema_fingerprint"],
        database_logical_name="database/main.sqlite3",
        database_sha256=manifest["database"]["sha256"],
        database_bytes=manifest["database"]["bytes"],
        files=source_files,
        provenance=dict(prov),
        configured_installation_id=prov["configured_installation_id"],
        installation_id=prov["installation_id"],
        control_id=prov["control_id"],
        generation=prov["generation"],
        close=lambda: None,
    )


def _verify_protection_artifacts(
    config: AppConfig, layout, manifest: dict[str, Any], guard: WorkGuard | None = None
) -> None:
    protection_id = manifest["protection_id"]
    active = guard or WorkGuard()
    active.check()
    db_path = layout.db.artifact_path("protection", protection_id)
    try:
        hash_file_verified(
            db_path,
            expected_bytes=manifest["database"]["bytes"],
            expected_sha256=manifest["database"]["sha256"],
            deadline=active.deadline,
            stop=active.stop,
            clock=active.clock,
        )
    except SystemRecoveryError as exc:
        raise _integrity("保护集数据库缺失或校验失败") from exc
    for companion in ("-wal", "-shm", "-journal"):
        if layout.db.artifact_path("protection", protection_id, companion=companion).exists():
            raise _integrity("保护集数据库包含不允许的伴随文件")
    expected_by_kind: dict[str, dict[str, tuple[int, str]]] = {
        "logos": {},
        "organization_logos": {},
        "history_objects": {},
    }
    for item in manifest["files"]:
        kind, relative = _relative_for_logical(item["logical_name"])
        expected_by_kind[kind][relative] = (item["byte_count"], item["sha256"])
    for kind in ("logos", "organization_logos", "history_objects"):
        spec = layout.spec(kind)
        artifact_dir = spec.artifact_path("protection", protection_id)
        try:
            info = os.lstat(artifact_dir)
        except OSError as exc:
            raise _integrity("保护集命名空间目录缺失") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise _integrity("保护集命名空间目录不合法")
        inventory = scan_tree(
            artifact_dir,
            deadline=active.deadline,
            stop=active.stop,
            clock=active.clock,
        )
        expected = expected_by_kind[kind]
        if len(inventory.files) != len(expected):
            raise _integrity("保护集命名空间文件集合不一致")
        for entry in inventory.files:
            active.check()
            target = expected.get(entry.relative_path)
            if target is None:
                raise _integrity("保护集包含未声明文件")
            if entry.byte_count != target[0]:
                raise _integrity("保护集文件大小不一致")
            # Hash is always re-read from bytes, not trusted from scan metadata.
            try:
                hash_file_verified(
                    artifact_dir / entry.relative_path,
                    expected_bytes=target[0],
                    expected_sha256=target[1],
                    deadline=active.deadline,
                    stop=active.stop,
                    clock=active.clock,
                )
            except SystemRecoveryError as exc:
                raise _integrity("保护集文件校验失败") from exc


def _capture_db(active_db: Path, scratch_db: Path, guard: WorkGuard | None = None) -> None:
    active = guard or WorkGuard()
    active.check()
    try:
        source = sqlite3.connect(readonly_uri(active_db), uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise _integrity("当前业务数据库不可读取") from exc
    try:
        destination = sqlite3.connect(str(scratch_db))
        try:
            active.check()

            def _progress(_status: int, _remaining: int, _total: int) -> None:
                active.check()

            source.backup(destination, pages=256, progress=_progress)
            destination.execute("PRAGMA journal_mode=DELETE")
            destination.commit()
        except SystemRecoveryError:
            raise
        except sqlite3.Error as exc:
            raise _integrity("无法捕获一致的业务数据库副本") from exc
        finally:
            destination.close()
    except SystemRecoveryError:
        raise
    finally:
        source.close()
    try:
        os.chmod(scratch_db, 0o600)
    except OSError as exc:
        raise _storage("无法设置保护集数据库权限") from exc


def _create_dir_exclusive(path: Path) -> None:
    try:
        os.mkdir(path, 0o700)
    except FileExistsError as exc:
        raise _storage("保护集产物已存在，拒绝覆盖") from exc
    except OSError as exc:
        raise _storage("无法创建保护集目录") from exc
    fsync_directory(path.parent)


def _cleanup_created(paths: list[Path]) -> None:
    for path in reversed(paths):
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.exists() or path.is_symlink():
                path.unlink()
        except OSError:
            pass


def capture_protection(
    config: AppConfig,
    *,
    request_id: str,
    protection_id: str,
    snapshot: GenerationSnapshot,
    deadline: float | None = None,
    stop: Any = None,
    clock: Any = None,
) -> ProtectionDescriptor:
    from src.services.system_recovery_verify import (
        current_app_version,
        runtime_schema_fingerprint,
        verify_candidate_database,
    )
    from src.services.system_recovery_storage import build_layout

    if not is_hex_id(request_id, 32) or not is_hex_id(protection_id, 32):
        raise SystemRecoveryError("SYSTEM_RECOVERY_INVALID_INPUT", "保护集参数不合法", 400)
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock, phase="protection")
    guard.check()
    _coherent_snapshot(config, snapshot, guard)
    layout = build_layout(config)
    require_protection_artifacts_absent(config, layout, protection_id, guard=guard)
    sidecar_directory(config, "protection")
    manifest_path = _manifest_path(config, protection_id)
    final_db = layout.db.artifact_path("protection", protection_id)
    final_dirs = {
        kind: layout.spec(kind).artifact_path("protection", protection_id)
        for kind in ("logos", "organization_logos", "history_objects")
    }
    scratch_root = sidecar_directory(config, "scratch")
    scratch_dir = Path(tempfile.mkdtemp(prefix="protection-", dir=str(scratch_root)))
    try:
        os.chmod(scratch_dir, 0o700)
        scratch_db = scratch_dir / "db.sqlite3"
        _capture_db(_absolute(config.db_path), scratch_db, guard)
        db_info = os.stat(scratch_db)
        if db_info.st_size <= 0 or db_info.st_size > MAX_DB_BYTES:
            raise _integrity("当前业务数据库大小不合法")
        report = verify_candidate_database(
            scratch_db,
            expected_schema_fingerprint=runtime_schema_fingerprint(config, guard=guard),
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
            phase=None,
        )
        guard.check()
        try:
            inventory = capture_inventory(
                scratch_db,
                config,
                limits=BackupLimits(max_active_projects=100000),
                stop=guard.stop,
                deadline=guard.deadline,
                clock=guard.clock,
            )
        except (BackupStopped, CaptureDeadline) as exc:
            raise _cancelled("保护集捕获已取消或超时") from exc
        except SystemBackupError as exc:
            raise _integrity("当前业务引用文件缺失或校验失败") from exc
        if len(inventory.files) > MAX_FILES or inventory.file_bytes > MAX_SET_BYTES:
            raise _integrity("保护集负载超出上限")
        guard.check()
        db_sha, db_size = hash_file_stream(
            scratch_db,
            max_bytes=MAX_DB_BYTES,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
        if db_size != db_info.st_size:
            raise _integrity("保护集数据库大小变化")
        files_payload = sorted(
            (
                {
                    "logical_name": item.logical_name,
                    "byte_count": item.byte_count,
                    "sha256": item.sha256,
                }
                for item in inventory.files
            ),
            key=lambda item: item["logical_name"],
        )
        projects_payload = []
        for project in sorted(inventory.projects, key=lambda item: item.project_id):
            revision = report.projects.get(project.project_id)
            if revision is None:
                raise _integrity("保护集项目设计状态缺失")
            if revision[0] != project.incarnation:
                raise _integrity("保护集项目设计身份不一致")
            projects_payload.append(
                {
                    "project_id": project.project_id,
                    "deleted": project.deleted,
                    "incarnation": revision[0],
                    "revision": revision[1],
                }
            )
        if len(projects_payload) != len(report.projects):
            raise _integrity("保护集项目列表与数据库不一致")
        manifest = {
            "format": PROTECTION_FORMAT,
            "protection_id": protection_id,
            "request_id": request_id,
            "created_at": _timestamp(),
            "provenance": {
                "configured_installation_id": configured_installation_id(config),
                "installation_id": snapshot.installation_id,
                "control_id": snapshot.control_id,
                "counter": snapshot.counter,
                "generation": snapshot.generation,
                "app_version": current_app_version(),
                "schema_fingerprint": report.schema_fingerprint,
            },
            "database": {
                "logical_name": "database/main.sqlite3",
                "sha256": db_sha,
                "bytes": db_size,
            },
            "files": files_payload,
            "projects": projects_payload,
        }
        _validate_manifest_structure(manifest)
        manifest_bytes = canonical_bytes(manifest)
        if len(manifest_bytes) > MAX_MANIFEST_BYTES:
            raise _integrity("保护集清单超出大小上限")
        created: list[Path] = []
        try:
            copy_file_verified(
                scratch_db,
                final_db,
                expected_sha256=db_sha,
                expected_bytes=db_size,
                deadline=guard.deadline,
                stop=guard.stop,
                clock=guard.clock,
            )
            created.append(final_db)
            for kind in ("logos", "organization_logos", "history_objects"):
                directory = final_dirs[kind]
                _create_dir_exclusive(directory)
                created.append(directory)
            for item in inventory.files:
                guard.check()
                kind, relative = _relative_for_logical(item.logical_name)
                target = final_dirs[kind] / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.parent != final_dirs[kind]:
                    os.chmod(target.parent, 0o700)
                copy_file_verified(
                    item.source,
                    target,
                    expected_sha256=item.sha256,
                    expected_bytes=item.byte_count,
                    deadline=guard.deadline,
                    stop=guard.stop,
                    clock=guard.clock,
                )
                fsync_directory(target.parent)
            for directory in final_dirs.values():
                fsync_directory(directory)
            _verify_protection_artifacts(config, layout, manifest, guard)
            guard.check()
            if manifest_path.exists():
                raise _storage("保护集清单已存在，拒绝覆盖")
            write_immutable_file(manifest_path, manifest_bytes, scratch=scratch_root)
            created.clear()
        except BaseException:
            _cleanup_created(created)
            raise
        manifest_sha = _sha(manifest_bytes)
        preview = _parse_manifest_bytes(read_private_bytes(manifest_path, max_bytes=MAX_MANIFEST_BYTES))
        if preview != manifest:
            raise _integrity("保护集清单回读不一致")
        file_total = sum(item.byte_count for item in inventory.files)
        total_bytes = db_size + file_total
        stored_bytes = total_bytes + len(manifest_bytes)
        return ProtectionDescriptor(
            protection_id=protection_id,
            request_id=request_id,
            manifest_sha256=manifest_sha,
            database_bytes=db_size,
            file_count=len(inventory.files),
            total_bytes=total_bytes,
            stored_bytes=stored_bytes,
        )
    finally:
        try:
            shutil.rmtree(scratch_dir)
        except OSError:
            pass


def _read_manifest(config: AppConfig, protection_id: str, expected_manifest_sha256: str) -> dict[str, Any]:
    if not is_hex_id(protection_id, 32):
        raise _integrity("保护集标识不合法")
    if not isinstance(expected_manifest_sha256, str) or not _HEX64.fullmatch(expected_manifest_sha256):
        raise _integrity("保护集清单摘要不合法")
    path = _manifest_path(config, protection_id)
    try:
        raw = read_private_bytes(path, max_bytes=MAX_MANIFEST_BYTES)
    except SystemRecoveryError as exc:
        if not path.exists():
            raise SystemRecoveryError(SYSTEM_RECOVERY_NOT_FOUND, "保护集不存在", 404) from exc
        raise
    if _sha(raw) != expected_manifest_sha256:
        raise _integrity("保护集清单摘要不一致")
    return _parse_manifest_bytes(raw)


def load_protection(
    config: AppConfig,
    protection_id: str,
    expected_manifest_sha256: str,
    *,
    snapshot: GenerationSnapshot,
    deadline: float | None = None,
    stop: Any = None,
    clock: Any = None,
):
    from src.services.system_recovery_storage import build_layout
    from src.services.system_recovery_verify import VerifiedSource

    guard = _guard_from(deadline=deadline, stop=stop, clock=clock, phase="verify")
    guard.check()
    manifest = _read_manifest(config, protection_id, expected_manifest_sha256)
    if manifest["protection_id"] != protection_id:
        raise _integrity("保护集标识不一致")
    prov = manifest["provenance"]
    if prov["configured_installation_id"] != configured_installation_id(config):
        raise _integrity("保护集不属于当前安装")
    if not isinstance(snapshot, GenerationSnapshot):
        raise _integrity("恢复代际快照不合法")
    if not is_hex_id(snapshot.installation_id, 32) or not is_hex_id(snapshot.control_id, 32):
        raise _integrity("恢复代际快照身份不合法")
    if not isinstance(snapshot.generation, str) or not _HEX64.fullmatch(snapshot.generation):
        raise _integrity("恢复代际快照标识不合法")
    if type(snapshot.counter) is not int or snapshot.counter < 0:
        raise _integrity("恢复代际快照计数不合法")
    # Authority comes only from independently loaded present control+marker anchors.
    # The caller snapshot is an expectation that must equal those anchors; a manifest
    # derived or fabricated future snapshot can never become its own authority.
    trusted = current_trusted_snapshot(config, guard)
    if snapshot != trusted:
        raise _integrity("保护集调用快照与当前可信安装不一致")
    if prov["installation_id"] != trusted.installation_id or prov["control_id"] != trusted.control_id:
        raise _integrity("保护集安装或控制身份与当前安装不一致")
    # Historical provenance is immutable: a protection captured at an earlier
    # generation remains selectable after a later fence of the same installation.
    # The counter must never be in the future relative to current trusted anchors,
    # and equal counters must carry the exact matching generation.
    if prov["counter"] > trusted.counter:
        raise _integrity("保护集代际计数晚于当前可信快照")
    if prov["counter"] == trusted.counter and prov["generation"] != trusted.generation:
        raise _integrity("保护集同代际标识与可信快照不一致")
    if prov["counter"] < trusted.counter and prov["generation"] == trusted.generation:
        raise _integrity("保护集历史代际标识与当前代际重复")
    layout = build_layout(config)
    _verify_protection_artifacts(config, layout, manifest, guard)
    source = _source_files_from_manifest(manifest, layout, config)
    return VerifiedSource(
        kind=source.kind,
        source_id=source.source_id,
        manifest_sha256=expected_manifest_sha256,
        app_version=source.app_version,
        schema_fingerprint=source.schema_fingerprint,
        database_logical_name=source.database_logical_name,
        database_sha256=source.database_sha256,
        database_bytes=source.database_bytes,
        files=source.files,
        provenance=source.provenance,
        configured_installation_id=source.configured_installation_id,
        installation_id=source.installation_id,
        control_id=source.control_id,
        generation=source.generation,
        close=lambda: None,
    )


def read_protection_snapshot(
    config: AppConfig, protection_id: str, *, deadline: float | None = None, stop: Any = None, clock: Any = None
) -> tuple[str, dict[str, Any], GenerationSnapshot]:
    """Read one manifest for restart resume without trusting it as a ready source."""
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    guard.check()
    if not is_hex_id(protection_id, 32):
        raise _integrity("保护集标识不合法")
    path = _manifest_path(config, protection_id)
    raw = read_private_bytes(path, max_bytes=MAX_MANIFEST_BYTES)
    manifest = _parse_manifest_bytes(raw)
    if manifest["protection_id"] != protection_id:
        raise _integrity("保护集标识不一致")
    prov = manifest["provenance"]
    snapshot = GenerationSnapshot(
        installation_id=prov["installation_id"],
        control_id=prov["control_id"],
        counter=prov["counter"],
        generation=prov["generation"],
    )
    return _sha(raw), manifest, snapshot


def _request_protection_lookup(
    config: AppConfig, request_id: str, *, create: bool, guard: WorkGuard | None = None
) -> tuple[str, str, dict[str, Any], GenerationSnapshot]:
    from src.services import system_backup_storage as backup_storage
    from src.services.system_recovery_storage import recovery_root

    if not is_hex_id(request_id, 32):
        raise _integrity("恢复请求标识不合法")
    directory = recovery_root(config) / "protection"
    if create:
        directory = sidecar_directory(config, "protection")
    else:
        if not os.path.lexists(directory):
            raise SystemRecoveryError(SYSTEM_RECOVERY_NOT_FOUND, "恢复请求缺少唯一的保护集", 404)
        try:
            with backup_storage._walk_trusted(directory, create=False, final_mode=0o700):
                pass
        except (SystemRecoveryError, OSError) as exc:
            raise _integrity("保护集目录不可安全访问") from exc
        except Exception as exc:
            raise _integrity("保护集目录不可安全访问") from exc
    if guard is not None:
        guard.check()
    try:
        names = sorted(os.listdir(directory))
    except OSError as exc:
        raise _integrity("保护集目录不可读取") from exc
    if len(names) > 10000:
        raise _integrity("保护集目录扫描超出上限")
    matches: list[tuple[str, str, dict[str, Any], GenerationSnapshot]] = []
    for name in names:
        if guard is not None:
            guard.check()
        if not name.endswith(".json") or not is_hex_id(name[:-5], 32):
            raise _integrity("保护集目录包含未知文件")
        raw = read_private_bytes(directory / name, max_bytes=MAX_MANIFEST_BYTES)
        manifest = _parse_manifest_bytes(raw)
        if manifest["protection_id"] != name[:-5]:
            raise _integrity("保护集清单命名不一致")
        if manifest["request_id"] != request_id:
            continue
        prov = manifest["provenance"]
        snapshot = GenerationSnapshot(
            installation_id=prov["installation_id"],
            control_id=prov["control_id"],
            counter=prov["counter"],
            generation=prov["generation"],
        )
        matches.append((manifest["protection_id"], _sha(raw), manifest, snapshot))
    if len(matches) > 1:
        raise _integrity("同一恢复请求存在多个保护集")
    if len(matches) != 1:
        raise SystemRecoveryError(SYSTEM_RECOVERY_NOT_FOUND, "恢复请求缺少唯一的保护集", 404)
    return matches[0]


def find_request_protection(config: AppConfig, request_id: str) -> tuple[str, str, dict[str, Any], GenerationSnapshot]:
    return _request_protection_lookup(config, request_id, create=True)


def read_request_protection_metadata(
    config: AppConfig, request_id: str, *, guard: WorkGuard | None = None
) -> tuple[str, str, dict[str, Any], GenerationSnapshot]:
    """Read-only request-bound protection metadata (never creates directories)."""
    return _request_protection_lookup(config, request_id, create=False, guard=guard)


def protection_directory_entries(config: AppConfig, protection_id: str) -> dict[str, Path]:
    from src.services.system_recovery_storage import build_layout

    layout = build_layout(config)
    return {
        "database": layout.db.artifact_path("protection", protection_id),
        "logos": layout.spec("logos").artifact_path("protection", protection_id),
        "organization_logos": layout.spec("organization_logos").artifact_path("protection", protection_id),
        "history_objects": layout.spec("history_objects").artifact_path("protection", protection_id),
    }


__all__ = [
    "PROTECTION_FORMAT",
    "ProtectionDescriptor",
    "capture_protection",
    "configured_installation_id",
    "current_trusted_snapshot",
    "find_request_protection",
    "load_protection",
    "protection_artifact_paths",
    "protection_directory_entries",
    "require_protection_artifacts_absent",
    "read_protection_snapshot",
    "read_request_protection_metadata",
]
