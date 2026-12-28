"""C8 closed source resolution, compatibility and bounded candidate verification."""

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
from pathlib import Path
from typing import Any, Callable

from src.config import AppConfig
from src.utils import readonly_uri
from src.services.system_backup_control import ControlStore
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_reader import open_package
from src.services.system_backup_types import MAX_DB_BYTES, MAX_FILES, MAX_SET_BYTES
from src.services.system_recovery_control import probe_control
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SYSTEM_RECOVERY_UNSUPPORTED,
    SystemRecoveryError,
)
from src.services.system_recovery_storage import (
    SCRATCH_MARGIN_BYTES,
    H2BudgetState,
    WorkGuard,
    _cancelled,
    _guard_from,
    build_layout,
    copy_file_verified,
    hash_file_stream,
    scratch_free_bytes,
    sidecar_directory,
)
from src.services.system_recovery_types import (
    REQUEST_PHASES,
    GenerationSnapshot,
    ProtectionSourceBinding,
    RequestSourceAuthority,
    derive_protection_id,
    is_hex_id,
)

_QUICK_ACCOUNTING_MAX = (1 << 63) - 1
_HEX32 = re.compile(r"[0-9a-f]{32}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_HISTORY_FILE = re.compile(r"(ecrf\.docx|acrf\.docx|logo\.bitmap)\Z")
_SAFE_NAME = re.compile(r"[A-Za-z0-9._-]{1,255}\Z")
_CHUNK = 1024 * 1024
_ALLOWED_AUTO_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
    sqlite3.SQLITE_PRAGMA,
}


@dataclass(frozen=True)
class VerifiedFile:
    logical_name: str
    source_path: Path
    byte_count: int
    sha256: str
    namespace: str


@dataclass(frozen=True)
class VerifiedSource:
    kind: str
    source_id: str
    manifest_sha256: str
    app_version: str
    schema_fingerprint: str
    database_logical_name: str
    database_sha256: str
    database_bytes: int
    files: dict[str, VerifiedFile]
    provenance: dict[str, Any]
    configured_installation_id: str
    installation_id: str
    control_id: str
    generation: str
    close: Callable[[], None]


@dataclass(frozen=True)
class SourceReport:
    h2: H2BudgetState
    database_sha256: str
    database_bytes: int
    schema_fingerprint: str
    projects: dict[int, tuple[str, int]]


@dataclass(frozen=True)
class PreviewResult:
    source_kind: str
    source_id: str
    manifest_sha256: str
    projects: dict[int, tuple[str, int]]
    report: SourceReport


def _integrity(detail: str = "恢复来源校验失败") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 422)


def _storage(detail: str = "恢复来源存储不可安全使用") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, detail, 500)


def _not_found(detail: str = "恢复来源不存在") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_NOT_FOUND, detail, 404)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def configured_installation_id(config: AppConfig) -> str:
    root = Path(os.path.abspath(config.system_backup_root))
    return hashlib.sha256(root.as_posix().encode("utf-8")).hexdigest()[:32]


def current_app_version() -> str:
    root = Path(__file__).resolve().parents[3]
    try:
        data = json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))
        version = data["version"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise _storage("无法确认当前应用版本") from exc
    if not isinstance(version, str) or not version:
        raise _storage("当前应用版本不合法")
    return version


def _schema_rows(database: Path, guard: WorkGuard | None = None) -> list[tuple[Any, ...]]:
    path = Path(database)
    active = guard or WorkGuard()
    active.check()
    try:
        connection = sqlite3.connect(readonly_uri(path), uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise _integrity("数据库模式不可读取") from exc
    try:

        def progress() -> int:
            if active.stop is not None and active.stop():
                return 1
            if active.deadline is not None and active.clock() > active.deadline:
                return 1
            return 0

        connection.set_progress_handler(progress, 1000)
        return connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc).lower():
            raise _cancelled("数据库模式读取被取消或超时") from exc
        raise _integrity("数据库模式不可读取") from exc
    except sqlite3.Error as exc:
        raise _integrity("数据库模式不可读取") from exc
    finally:
        try:
            connection.set_progress_handler(None, 0)
        except sqlite3.Error:
            pass
        connection.close()


def schema_fingerprint_from_rows(rows: list[tuple[Any, ...]]) -> str:
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return _sha(payload)


def runtime_schema_fingerprint(config: AppConfig, guard: WorkGuard | None = None) -> str:
    return database_schema_fingerprint(Path(config.db_path), guard=guard)


def database_schema_fingerprint(database: Path, guard: WorkGuard | None = None) -> str:
    return schema_fingerprint_from_rows(_schema_rows(Path(database), guard))


def _classify_logical(logical: str) -> str:
    if logical == "database/main.sqlite3":
        return "database"
    if logical.startswith("logos/"):
        name = logical[len("logos/") :]
        if "/" not in name and _SAFE_NAME.fullmatch(name) and name not in {".", ".."}:
            return "logos"
        raise _integrity("项目 Logo 逻辑名不合法")
    if logical.startswith("organization-logos/"):
        name = logical[len("organization-logos/") :]
        if "/" not in name and _SAFE_NAME.fullmatch(name) and name not in {".", ".."}:
            return "organization_logos"
        raise _integrity("机构 Logo 逻辑名不合法")
    if logical.startswith("history/objects/"):
        rest = logical[len("history/objects/") :]
        parts = rest.split("/")
        if len(parts) == 2 and is_hex_id(parts[0], 32) and _HISTORY_FILE.fullmatch(parts[1]):
            return "history_objects"
        raise _integrity("历史原件逻辑名不合法")
    if logical.startswith("records/"):
        return "records"
    raise _integrity("恢复来源包含未知命名空间")


def _read_h2(connection: sqlite3.Connection) -> H2BudgetState:
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='design_quick_safety_state'"
    ).fetchone()
    if exists is None:
        return H2BudgetState(valid=False)
    try:
        row = connection.execute(
            "SELECT scheduled_limit_bytes, protection_limit_bytes, scheduled_stored_bytes,"
            " protection_stored_bytes, scheduled_snapshot_count, protection_snapshot_count"
            " FROM design_quick_safety_state WHERE id=1"
        ).fetchone()
    except sqlite3.Error:
        return H2BudgetState(valid=False)
    if row is None:
        return H2BudgetState(valid=False)
    limits = (row[0], row[1])
    counts = tuple(row[2:])
    valid_limits = limits == (None, None) or all(
        type(value) is int and 1 <= value <= _QUICK_ACCOUNTING_MAX for value in limits
    )
    valid_counts = all(type(value) is int and 0 <= value <= _QUICK_ACCOUNTING_MAX for value in counts)
    if not valid_limits or not valid_counts:
        return H2BudgetState(valid=False)
    configured = limits[0] is not None
    return H2BudgetState(
        valid=True,
        configured=configured,
        scheduled_limit=limits[0],
        protection_limit=limits[1],
        scheduled_stored_bytes=int(counts[0]),
        protection_stored_bytes=int(counts[1]),
        scheduled_snapshot_count=int(counts[2]),
        protection_snapshot_count=int(counts[3]),
    )


def read_database_h2_state(database_path: Path, *, immutable: bool = False) -> H2BudgetState:
    """Read the H2 safety budget through a read-only database handle.

    Only a sealed source uses ``immutable`` (main file only, no sidecars).
    The live read includes the WAL and may create SQLite sidecars.
    """
    path = Path(database_path)
    query = "mode=ro&immutable=1" if immutable else "mode=ro"
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?{query}", uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise _integrity("恢复候选数据库不可读取") from exc
    try:
        return _read_h2(connection)
    except sqlite3.Error as exc:
        raise _integrity("恢复候选数据库校验失败") from exc
    finally:
        connection.close()


def _project_states(connection: sqlite3.Connection) -> dict[int, tuple[str, int]]:
    rows = connection.execute(
        "SELECT p.id AS id, s.project_id AS state_id, s.incarnation AS incarnation,"
        " s.revision AS revision FROM project p LEFT JOIN project_design_state s ON s.project_id=p.id"
        " ORDER BY p.id"
    ).fetchall()
    if len(rows) > 100000:
        raise _integrity("恢复候选项目数量超出上限")
    projects: dict[int, tuple[str, int]] = {}
    for row in rows:
        pid = int(row[0])
        state_id = row[1]
        incarnation = row[2]
        revision = row[3]
        if state_id is None:
            raise _integrity("恢复候选项目设计状态缺失")
        if not isinstance(incarnation, str) or not _HEX32.fullmatch(incarnation):
            raise _integrity("恢复候选项目设计身份不合法")
        if type(revision) is not int or not 0 <= revision <= _QUICK_ACCOUNTING_MAX:
            raise _integrity("恢复候选项目修订号不合法")
        projects[pid] = (incarnation, revision)
    states = connection.execute("SELECT project_id FROM project_design_state").fetchall()
    if {int(row[0]) for row in states} != set(projects):
        raise _integrity("恢复候选项目设计状态存在孤立记录")
    return projects


def _check_references(connection: sqlite3.Connection, logical_names: set[str]) -> None:
    for row in connection.execute(
        "SELECT company_logo_path FROM project WHERE company_logo_path IS NOT NULL"
    ).fetchall():
        name = row[0]
        if not isinstance(name, str) or not _SAFE_NAME.fullmatch(name) or f"logos/{name}" not in logical_names:
            raise _integrity("恢复候选引用的项目 Logo 缺失")
    exists_org = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='organization_preset'"
    ).fetchone()
    if exists_org is not None:
        for row in connection.execute(
            "SELECT logo_path FROM organization_preset WHERE logo_path IS NOT NULL"
        ).fetchall():
            name = row[0]
            if (
                not isinstance(name, str)
                or not _SAFE_NAME.fullmatch(name)
                or f"organization-logos/{name}" not in logical_names
            ):
                raise _integrity("恢复候选引用的机构 Logo 缺失")
    exists_baseline = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='design_baseline'"
    ).fetchone()
    if exists_baseline is None:
        return
    referenced_keys: set[str] = set()
    for row in connection.execute(
        "SELECT id, storage_key, asset_hash FROM design_baseline WHERE status='complete' ORDER BY id"
    ).fetchall():
        baseline_id = row[0]
        key = row[1]
        asset_hash = row[2]
        if not isinstance(key, str) or not _HEX32.fullmatch(key):
            raise _integrity("恢复候选历史原件标识不合法")
        if not isinstance(baseline_id, str):
            raise _integrity("恢复候选历史记录标识不合法")
        referenced_keys.add(key)
        artifacts = connection.execute(
            "SELECT kind, byte_count, sha256 FROM design_baseline_artifact WHERE baseline_id=?",
            (baseline_id,),
        ).fetchall()
        kinds = {item[0] for item in artifacts}
        if kinds != {"ecrf", "acrf"} or len(artifacts) != 2:
            raise _integrity("恢复候选历史原件索引不完整")
        for item in artifacts:
            kind, byte_count, digest = item[0], item[1], item[2]
            if type(byte_count) is not int or not 0 < byte_count <= MAX_SET_BYTES:
                raise _integrity("恢复候选历史原件大小不合法")
            if not isinstance(digest, str) or not _HEX64.fullmatch(digest):
                raise _integrity("恢复候选历史原件摘要不合法")
            if f"history/objects/{key}/{kind}.docx" not in logical_names:
                raise _integrity("恢复候选历史原件缺失")
        logo_name = f"history/objects/{key}/logo.bitmap"
        if asset_hash is None:
            if logo_name in logical_names:
                raise _integrity("恢复候选历史记录包含未声明 Logo")
        else:
            if not isinstance(asset_hash, str) or not _HEX64.fullmatch(asset_hash):
                raise _integrity("恢复候选历史 Logo 摘要不合法")
            if logo_name not in logical_names:
                raise _integrity("恢复候选历史 Logo 缺失")
    history_names: set[str] = set()
    for name in logical_names:
        if name.startswith("history/objects/"):
            key = name[len("history/objects/") :].split("/", 1)[0]
            history_names.add(key)
    if not history_names.issubset(referenced_keys):
        raise _integrity("恢复候选包含未引用的历史原件")


def _hash_database(path: Path, guard: WorkGuard | None = None) -> tuple[str, int]:
    active = guard or WorkGuard()
    active.check()
    if not path.is_file() or path.is_symlink():
        raise _integrity("恢复候选数据库缺失")
    try:
        digest, total = hash_file_stream(
            path,
            max_bytes=MAX_DB_BYTES,
            deadline=active.deadline,
            stop=active.stop,
            clock=active.clock,
        )
    except SystemRecoveryError as exc:
        if exc.code == SYSTEM_RECOVERY_INTEGRITY_FAILED and "超出" in exc.detail:
            raise _integrity("恢复候选数据库超出大小上限") from exc
        raise
    except OSError as exc:
        raise _integrity("恢复候选数据库不可读取") from exc
    if total <= 0:
        raise _integrity("恢复候选数据库为空")
    return digest, total


def verify_candidate_database(
    database_path: Path,
    *,
    expected_schema_fingerprint: str | None = None,
    source_logical_names: set[str] | None = None,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
    phase: str | None = "verify",
) -> SourceReport:
    path = Path(database_path)
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock, phase=phase)
    guard.check()
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise _integrity("恢复候选数据库缺失") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _integrity("恢复候选数据库不是受信任的普通文件")
    if info.st_size <= 0 or info.st_size > MAX_DB_BYTES:
        raise _integrity("恢复候选数据库大小不合法")
    try:
        connection = sqlite3.connect(readonly_uri(path), uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise _integrity("恢复候选数据库不可读取") from exc

    def progress() -> int:
        if guard.stop is not None and guard.stop():
            return 1
        if guard.deadline is not None and guard.clock() > guard.deadline:
            return 1
        return 0

    def authorizer(action: int, arg1: Any, arg2: Any, _database: Any, _trigger: Any) -> int:
        if action in _ALLOWED_AUTO_ACTIONS:
            if action == sqlite3.SQLITE_PRAGMA and arg1 not in {
                "integrity_check",
                "foreign_key_check",
                "table_info",
                "index_list",
            }:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    try:
        connection.set_authorizer(authorizer)
        connection.set_progress_handler(progress, 1000)
        rows = connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
        schema_fp = schema_fingerprint_from_rows(rows)
        if expected_schema_fingerprint is not None and schema_fp != expected_schema_fingerprint:
            raise _integrity("恢复候选数据库模式与当前安装不一致")
        table_names = {row[1] for row in rows if row[0] == "table"}
        for required in ("project", "project_design_state", "user", "agent_credential", "agent_operation"):
            if required not in table_names:
                raise _integrity("恢复候选数据库缺少必要业务表")
        h2 = _read_h2(connection)
        if not h2.valid:
            raise _integrity("恢复候选 H2 安全预算损坏，拒绝恢复")
        projects = _project_states(connection)
        if source_logical_names is not None:
            _check_references(connection, source_logical_names)
        guard.check()
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchall()
        except sqlite3.DatabaseError as exc:
            raise _integrity("恢复候选数据库完整性校验失败") from exc
        if integrity != [("ok",)]:
            raise _integrity("恢复候选数据库完整性校验失败")
        guard.check()
        try:
            if connection.execute("PRAGMA foreign_key_check").fetchall():
                raise _integrity("恢复候选数据库外键校验失败")
        except sqlite3.DatabaseError as exc:
            raise _integrity("恢复候选数据库外键校验失败") from exc
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc).lower():
            raise _cancelled("恢复候选校验被取消或超时") from exc
        raise _integrity("恢复候选数据库校验失败") from exc
    except sqlite3.DatabaseError as exc:
        raise _integrity("恢复候选数据库校验失败") from exc
    finally:
        try:
            connection.set_progress_handler(None, 0)
            connection.set_authorizer(None)
        except sqlite3.Error:
            pass
        connection.close()
    sha, size = _hash_database(path, guard)
    return SourceReport(
        h2=h2,
        database_sha256=sha,
        database_bytes=size,
        schema_fingerprint=schema_fp,
        projects=projects,
    )


def _open_full_set_package(
    directory: Path,
    target_id: str,
    expected_manifest_sha256: str,
    guard: WorkGuard | None = None,
) -> tuple[VerifiedSource, Path]:
    try:
        # The C7 reader only observes this cooperative check between blocking reads;
        # a single blocking syscall or manifest parse can still run to completion.
        package = open_package(
            directory,
            expected_manifest_sha256=expected_manifest_sha256,
            check=guard.check if guard is not None else None,
        )
    except SystemBackupError as exc:
        raise _integrity("恢复来源封装或成员校验失败") from exc
    try:
        if guard is not None:
            guard.check()
        manifest = package.manifest
        if manifest.set_id != target_id:
            raise _integrity("恢复来源清单标识不一致")
        entries: dict[str, VerifiedFile] = {}
        database_entry = None
        for entry in manifest.entries:
            if guard is not None:
                guard.check()
            kind = _classify_logical(entry.logical_name)
            if kind == "database":
                if database_entry is not None or entry.logical_name != manifest.database_entry:
                    raise _integrity("恢复来源数据库条目重复或不一致")
                if entry.sha256 != manifest.database_sha256 or entry.byte_count != manifest.database_bytes:
                    raise _integrity("恢复来源数据库条目与清单不一致")
                database_entry = entry
            if kind == "records":
                continue
            if entry.logical_name in entries:
                raise _integrity("恢复来源成员重复")
            entries[entry.logical_name] = VerifiedFile(
                logical_name=entry.logical_name,
                source_path=package.directory / entry.logical_name,
                byte_count=entry.byte_count,
                sha256=entry.sha256,
                namespace=kind,
            )
        if database_entry is None or "database/main.sqlite3" not in entries:
            raise _integrity("恢复来源缺少数据库条目")
        if len(entries) > MAX_FILES or sum(item.byte_count for item in entries.values()) > MAX_SET_BYTES:
            raise _integrity("恢复来源负载超出上限")
        prov = manifest.provenance
        source = VerifiedSource(
            kind="full_set",
            source_id=target_id,
            manifest_sha256=expected_manifest_sha256,
            app_version=manifest.app_version,
            schema_fingerprint=manifest.schema_fingerprint,
            database_logical_name="database/main.sqlite3",
            database_sha256=manifest.database_sha256,
            database_bytes=manifest.database_bytes,
            files=entries,
            provenance={
                "configured_installation_id": prov.installation_id,
                "installation_id": prov.installation_id,
                "installation_id_configured": prov.installation_id,
                "app_version": manifest.app_version,
                "schema_fingerprint": manifest.schema_fingerprint,
            },
            configured_installation_id=prov.installation_id,
            installation_id=prov.installation_id,
            control_id="",
            generation="",
            close=package.close,
        )
        return source, package.directory
    except BaseException:
        try:
            package.close()
        except Exception:
            pass
        raise


def _full_set_source(
    config: AppConfig,
    target_id: str,
    expected_manifest_sha256: str,
    guard: WorkGuard | None = None,
    *,
    require_pin: bool = True,
) -> VerifiedSource:
    if guard is not None:
        guard.check()
    if not is_hex_id(target_id, 32):
        raise _not_found()
    if not isinstance(expected_manifest_sha256, str) or not _HEX64.fullmatch(expected_manifest_sha256):
        raise _integrity("恢复来源清单摘要不合法")
    probe = probe_control(config)
    if not probe.present or not probe.c7_present:
        raise _not_found()
    store = ControlStore(config)
    try:
        descriptor = None
        page = 1
        total = None
        while total is None or (page - 1) * 100 < total:
            if guard is not None:
                guard.check()
            page_view = store.list_sets(page=page, limit=100)
            total = page_view.total
            for item in page_view.items:
                if item.set_id == target_id:
                    descriptor = item
                    break
            if descriptor is not None or page * 100 >= total:
                break
            page += 1
        if descriptor is None:
            raise _not_found()
        if not descriptor.usable:
            raise SystemRecoveryError(SYSTEM_RECOVERY_UNSUPPORTED, "恢复来源备份集不可用", 422)
        if descriptor.manifest_sha256 != expected_manifest_sha256:
            raise _integrity("恢复来源清单摘要不一致")
        if require_pin and not store.is_pinned(target_id):
            raise _integrity("恢复来源备份集未被当前恢复请求保留")
    except SystemBackupError as exc:
        raise _storage("恢复来源目录不可用") from exc
    finally:
        store.close()
    if guard is not None:
        guard.check()
    directory = Path(os.path.abspath(config.system_backup_root)) / "sets" / target_id
    source, _opened_directory = _open_full_set_package(directory, target_id, expected_manifest_sha256, guard)
    return source


def _valid_authority_receipt_shape(authority: object) -> bool:
    if type(authority) is not RequestSourceAuthority:
        return False
    if (
        type(authority.request_id) is not str
        or type(authority.target_kind) is not str
        or type(authority.target_id) is not str
        or type(authority.expected_manifest_sha256) is not str
        or not is_hex_id(authority.request_id, 32)
        or authority.target_kind not in {"full_set", "protection"}
        or not is_hex_id(authority.target_id, 32)
        or not is_hex_id(authority.expected_manifest_sha256, 64)
        or type(authority.source_pin_id) is not int
        or authority.source_pin_id <= 0
        or type(authority.phase) is not str
        or authority.phase not in REQUEST_PHASES
    ):
        return False
    snapshot = authority.snapshot
    if (
        type(snapshot) is not GenerationSnapshot
        or type(snapshot.installation_id) is not str
        or type(snapshot.control_id) is not str
        or type(snapshot.generation) is not str
        or not is_hex_id(snapshot.installation_id, 32)
        or not is_hex_id(snapshot.control_id, 32)
        or type(snapshot.counter) is not int
        or snapshot.counter < 0
        or not is_hex_id(snapshot.generation, 64)
    ):
        return False
    binding = authority.protection_binding
    if authority.target_kind == "full_set":
        if binding is not None:
            return False
    elif (
        type(binding) is not ProtectionSourceBinding
        or type(binding.producer_request_id) is not str
        or type(binding.pair_id) is not str
        or type(binding.pre_generation) is not str
        or type(binding.pre_counter) is not int
        or not is_hex_id(binding.producer_request_id, 32)
        or not is_hex_id(binding.pair_id, 32)
        or not is_hex_id(binding.pre_generation, 64)
        or not 0 <= binding.pre_counter < snapshot.counter
    ):
        return False
    root_path = authority.root_path
    if (
        type(root_path) is not str
        or not root_path
        or not os.path.isabs(root_path)
        or os.path.abspath(root_path) != root_path
    ):
        return False
    for identity in (authority.root_identity, authority.file_identity):
        if (
            type(identity) is not tuple
            or len(identity) != 2
            or any(type(part) is not int or part < 0 for part in identity)
        ):
            return False
    return True


def _require_protection_producer(source: VerifiedSource, producer_request_id: str) -> None:
    """Recompute the protection id from manifest provenance and bind it to the source."""
    provenance = source.provenance
    derived = derive_protection_id(
        request_id=producer_request_id,
        installation_id=provenance["installation_id"],
        control_id=provenance["control_id"],
        generation=provenance["generation"],
        counter=provenance["counter"],
    )
    if derived != source.source_id:
        raise _integrity("保护集来源与产出请求不一致")


def resolve_request_source(
    config: AppConfig,
    authority: RequestSourceAuthority,
    *,
    control: Any,
    snapshot: GenerationSnapshot,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> VerifiedSource:
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    guard.check()
    if not _valid_authority_receipt_shape(authority):
        raise _integrity("恢复来源请求授权不合法")
    if type(snapshot) is not GenerationSnapshot or not _valid_snapshot_shape(snapshot):
        raise _integrity("恢复代际快照不合法")
    if not (snapshot == authority.snapshot):
        raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "系统恢复代际已变化，请重新确认后再操作", 409)
    if os.path.abspath(config.system_backup_root) != authority.root_path:
        raise _storage()
    if authority.target_kind == "protection":
        return _resolve_protection_request_source(config, authority, control=control, snapshot=snapshot, guard=guard)
    directory = Path(authority.root_path) / "sets" / authority.target_id
    control.read_request_source_authority(authority.request_id, expected=authority)
    guard.check()
    source, opened_directory = _open_full_set_package(
        directory, authority.target_id, authority.expected_manifest_sha256, guard
    )
    try:
        if opened_directory != directory:
            raise _storage()
        for item in source.files.values():
            guard.check()
            if item.source_path != directory / item.logical_name:
                raise _storage()
        guard.check()
        control.read_request_source_authority(authority.request_id, expected=authority)
        if os.path.abspath(config.system_backup_root) != authority.root_path:
            raise _storage()
        guard.check()
        return source
    except BaseException:
        source.close()
        raise


def _resolve_protection_request_source(
    config: AppConfig,
    authority: RequestSourceAuthority,
    *,
    control: Any,
    snapshot: GenerationSnapshot,
    guard: WorkGuard,
) -> VerifiedSource:
    from src.services.system_recovery_protection import load_protection

    binding = authority.protection_binding
    if type(binding) is not ProtectionSourceBinding:
        raise _integrity("恢复来源请求授权不合法")
    control.read_request_source_authority(authority.request_id, expected=authority)
    guard.check()
    source = load_protection(
        config,
        authority.target_id,
        authority.expected_manifest_sha256,
        snapshot=snapshot,
        deadline=guard.deadline,
        stop=guard.stop,
        clock=guard.clock,
    )
    try:
        _require_protection_producer(source, binding.producer_request_id)
        guard.check()
        control.read_request_source_authority(authority.request_id, expected=authority)
        if os.path.abspath(config.system_backup_root) != authority.root_path:
            raise _storage()
        guard.check()
        return source
    except BaseException:
        source.close()
        raise


def _valid_snapshot_shape(snapshot: GenerationSnapshot) -> bool:
    return (
        type(snapshot.installation_id) is str
        and type(snapshot.control_id) is str
        and type(snapshot.generation) is str
        and is_hex_id(snapshot.installation_id, 32)
        and is_hex_id(snapshot.control_id, 32)
        and type(snapshot.counter) is int
        and snapshot.counter >= 0
        and is_hex_id(snapshot.generation, 64)
    )


def resolve_source(
    config: AppConfig,
    *,
    target_kind: str,
    target_id: str,
    expected_manifest_sha256: str,
    snapshot: GenerationSnapshot,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> VerifiedSource:
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    guard.check()
    if not isinstance(snapshot, GenerationSnapshot):
        raise _integrity("恢复代际快照不合法")
    if target_kind == "full_set":
        source = _full_set_source(config, target_id, expected_manifest_sha256, guard=guard)
        try:
            guard.check()
            return source
        except BaseException:
            source.close()
            raise
    if target_kind == "protection":
        from src.services.system_recovery_protection import load_protection

        return load_protection(
            config,
            target_id,
            expected_manifest_sha256,
            snapshot=snapshot,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
    raise SystemRecoveryError(SYSTEM_RECOVERY_UNSUPPORTED, "恢复来源类型不受支持", 422)


def resolve_review_source(
    config: AppConfig,
    *,
    control: Any,
    target_kind: str,
    target_id: str,
    expected_manifest_sha256: str,
    snapshot: GenerationSnapshot,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> VerifiedSource:
    """Open and verify a review-selected source before any pin exists.

    The caller keeps the source open until ``publish_review`` returns; that call
    is the authoritative eligibility check.
    """
    from src.services.system_recovery_protection import current_trusted_snapshot, load_protection

    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    guard.check()
    if (
        type(target_kind) is not str
        or type(target_id) is not str
        or type(expected_manifest_sha256) is not str
        or type(snapshot) is not GenerationSnapshot
        or not is_hex_id(target_id, 32)
        or not is_hex_id(expected_manifest_sha256, 64)
        or not _valid_snapshot_shape(snapshot)
    ):
        raise _integrity("恢复来源选择不合法")
    if target_kind not in {"full_set", "protection"}:
        raise SystemRecoveryError(SYSTEM_RECOVERY_UNSUPPORTED, "恢复来源类型不受支持", 422)

    def _confirm_snapshot() -> None:
        if current_trusted_snapshot(config, guard) != snapshot:
            raise SystemRecoveryError(
                SYSTEM_RECOVERY_GENERATION_MISMATCH, "系统恢复代际已变化，请重新确认后再操作", 409
            )

    def _confirm_listed() -> str:
        listed = [
            item
            for item in control.list_protection_sources()
            if item.protection_id == target_id and item.manifest_sha256 == expected_manifest_sha256
        ]
        if not listed:
            raise _not_found("恢复来源保护不可用")
        return listed[0].producer_request_id

    _confirm_snapshot()
    producer_request_id = _confirm_listed() if target_kind == "protection" else None
    if target_kind == "protection":
        source = load_protection(
            config,
            target_id,
            expected_manifest_sha256,
            snapshot=snapshot,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
    else:
        source = _full_set_source(config, target_id, expected_manifest_sha256, guard=guard, require_pin=False)
    try:
        if producer_request_id is not None:
            _require_protection_producer(source, producer_request_id)
        _confirm_snapshot()
        if target_kind == "protection":
            _confirm_listed()
        guard.check()
        return source
    except BaseException:
        source.close()
        raise


def ensure_source_compatible(
    config: AppConfig,
    source: VerifiedSource,
    *,
    runtime_fingerprint: str | None = None,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> str:
    if not isinstance(source, VerifiedSource):
        raise _integrity("恢复来源对象不合法")
    if source.kind == "full_set":
        if source.configured_installation_id != configured_installation_id(config):
            raise _integrity("恢复来源不属于当前安装")
    elif source.kind == "protection":
        if source.configured_installation_id != configured_installation_id(config):
            raise _integrity("保护集不属于当前安装")
    else:
        raise SystemRecoveryError(SYSTEM_RECOVERY_UNSUPPORTED, "恢复来源类型不受支持", 422)
    try:
        current_version = current_app_version()
    except SystemRecoveryError:
        current_version = None
    if source.app_version == "unavailable" or current_version is None or source.app_version != current_version:
        raise SystemRecoveryError(SYSTEM_RECOVERY_UNSUPPORTED, "恢复来源应用版本与当前版本不一致", 422)
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    guard.check()
    runtime_fp = runtime_fingerprint or runtime_schema_fingerprint(config, guard=guard)
    if source.schema_fingerprint != runtime_fp:
        raise _integrity("恢复来源数据库模式与当前安装不一致")
    return runtime_fp


def _inspect_candidate_copy(database: Path, inspect: Callable[[sqlite3.Connection], None]) -> None:
    """Run one caller callback over a read-only handle to the verified private copy."""
    try:
        connection = sqlite3.connect(readonly_uri(database), uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise _integrity("恢复候选数据库不可读取") from exc
    try:
        inspect(connection)
    finally:
        connection.close()


def preview_recovery_source(
    config: AppConfig,
    *,
    target_kind: str,
    target_id: str,
    expected_manifest_sha256: str,
    snapshot: GenerationSnapshot,
    runtime_fingerprint: str | None = None,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
    phase: str = "preflight",
    source: VerifiedSource | None = None,
    before_copy: Callable[[], None] | None = None,
    inspect: Callable[[sqlite3.Connection], None] | None = None,
) -> PreviewResult:
    borrowed = source is not None
    if borrowed:
        if type(source) is not VerifiedSource:
            raise _integrity("恢复来源对象不合法")
        if type(snapshot) is not GenerationSnapshot:
            raise _integrity("恢复代际快照不合法")
        if (
            source.kind != target_kind
            or source.source_id != target_id
            or source.manifest_sha256 != expected_manifest_sha256
        ):
            raise _integrity("恢复来源选择器不一致")
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock, phase=phase)
    guard.check()
    if not borrowed:
        source = resolve_source(
            config,
            target_kind=target_kind,
            target_id=target_id,
            expected_manifest_sha256=expected_manifest_sha256,
            snapshot=snapshot,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
    scratch_dir: Path | None = None
    try:
        guard.check()
        runtime_fp = ensure_source_compatible(
            config,
            source,
            runtime_fingerprint=runtime_fingerprint,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
        if before_copy is not None:
            before_copy()
        build_layout(config)
        if scratch_free_bytes(config) < source.database_bytes + SCRATCH_MARGIN_BYTES:
            raise _storage("备份目录所在磁盘的可用空间不足，无法检查备份")
        root = sidecar_directory(config, "scratch")
        scratch_dir = Path(tempfile.mkdtemp(prefix="preview-", dir=str(root)))
        os.chmod(scratch_dir, 0o700)
        db_copy = scratch_dir / "candidate.sqlite3"
        db_entry = source.files.get("database/main.sqlite3")
        if db_entry is None:
            raise _integrity("恢复来源缺少数据库条目")
        copy_file_verified(
            db_entry.source_path,
            db_copy,
            expected_sha256=source.database_sha256,
            expected_bytes=source.database_bytes,
            max_bytes=MAX_DB_BYTES,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
        try:
            with db_copy.open("rb") as handle:
                header = handle.read(20)
        except OSError as exc:
            raise _integrity("恢复候选数据库不可读取") from exc
        if len(header) < 20 or header[18] != 1 or header[19] != 1:
            raise _integrity("恢复候选数据库日志模式不受支持")
        report = verify_candidate_database(
            db_copy,
            expected_schema_fingerprint=runtime_fp,
            source_logical_names=set(source.files),
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
            phase=None,
        )
        if inspect is not None:
            # The report re-hashed the written copy; the callback must only see source bytes.
            if report.database_sha256 != source.database_sha256 or report.database_bytes != source.database_bytes:
                raise _integrity("恢复候选数据库与来源不一致")
            guard.check()
            _inspect_candidate_copy(db_copy, inspect)
        return PreviewResult(
            source_kind=source.kind,
            source_id=source.source_id,
            manifest_sha256=source.manifest_sha256,
            projects=dict(report.projects),
            report=report,
        )
    finally:
        try:
            if not borrowed:
                source.close()
        finally:
            if scratch_dir is not None:
                try:
                    shutil.rmtree(scratch_dir)
                except OSError:
                    pass


__all__ = [
    "PreviewResult",
    "SourceReport",
    "VerifiedFile",
    "VerifiedSource",
    "configured_installation_id",
    "current_app_version",
    "ensure_source_compatible",
    "preview_recovery_source",
    "read_database_h2_state",
    "resolve_review_source",
    "resolve_source",
    "runtime_schema_fingerprint",
    "database_schema_fingerprint",
    "verify_candidate_database",
]
