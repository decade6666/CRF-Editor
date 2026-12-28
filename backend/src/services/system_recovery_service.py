"""C8 controlled storage/protection/activation service core.

This module provides the typed storage/plan/switch/rollback primitives used by the
future HTTP coordinator and B startup callbacks. It never enables the real
application startup path by itself.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import sqlite3
import stat
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from src.config import AppConfig
from src.utils import readonly_uri
from src.services import system_backup_guard as backup_guard
from src.services import system_backup_storage as backup_storage
from src.services import system_maintenance
from src.services import system_recovery_storage as recovery_storage
from src.services.design_revision_service import (
    ActivationPlan,
    ActivationPlanError,
    apply_fixed_activation_plan,
    build_activation_plans,
    parse_activation_plan,
)
from src.services.system_recovery_bootstrap import (
    RecoveryCapabilityUnavailable,
    RecoveryResumeOutcome,
    StartupRecoveryContext,
)
from src.services.system_backup_errors import SystemBackupError
from src.services import system_backup_inventory as backup_inventory
from src.services.system_backup_inventory import capture_inventory
from src.services.system_backup_types import MAX_DB_BYTES, MAX_MANIFEST_BYTES, BackupLimits
from src.services.system_recovery_auth import (
    RECOVERY_AUTH_PROOF_INPUT_INVALID,
    RecoveryAuthError,
    TargetProofSourceContext,
    verify_target_admin_proof,
)
from src.services.system_recovery_control import (
    SystemRecoveryControl,
    _validate_actor as _control_validate_actor,
    _validate_target_fields as _control_validate_target_fields,
    probe_control,
)
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_BLOCKED,
    SYSTEM_RECOVERY_BUSY,
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_INVALID_INPUT,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
    SYSTEM_RECOVERY_STALE_STATE,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_generation import read_marker
from src.services.system_recovery_protection import (
    ProtectionDescriptor,
    capture_protection,
    configured_installation_id,
    current_trusted_snapshot,
    load_protection,
    protection_artifact_paths,
    read_request_protection_metadata,
    require_protection_artifacts_absent,
)
from src.services.system_recovery_rollback_proof import (
    check_interrupted_files,
    compare_with_protection,
    discard_private_copy,
    prove_interrupted_rollback,
)
from src.services.system_recovery_storage import (
    PHASE_SECONDS,
    SCRATCH_MARGIN_BYTES,
    DeviceNeed,
    H2BudgetState,
    RecoveryLayout,
    TreeInventory,
    WorkGuard,
    _cancelled,
    build_layout,
    copy_file_verified,
    directory_free_bytes,
    evaluate_space_admission,
    fsync_directory,
    h2_admission_reserve,
    hash_file_stream,
    path_identity,
    phase_guard,
    read_private_bytes,
    scan_tree,
    scratch_device,
    scratch_free_bytes,
    sidecar_directory,
    write_atomic_file,
    write_immutable_file,
)
from src.services.system_recovery_types import (
    MAX_GLOBAL_REVIEWS,
    MAX_PLAN_BYTES,
    MAX_RECEIPT_BYTES,
    MAX_ROLLBACK_ATTEMPTS,
    MAX_STORED_PAIRS,
    PRE_FENCE_PHASES,
    PROOF_MAX_PASSWORD_BYTES,
    ActivationPlanDescriptor,
    ActivationPlanRecord,
    GenerationSnapshot,
    RecoveryActor,
    ReviewPublication,
    TargetAdminProof,
    canonical_bytes,
    derive_protection_id,
    is_hex_id,
    plan_descriptor_digest,
)
from src.services.system_recovery_verify import (
    PreviewResult,
    VerifiedSource,
    preview_recovery_source,
    read_database_h2_state,
    resolve_request_source,
    resolve_review_source,
    database_schema_fingerprint,
    runtime_schema_fingerprint,
    verify_candidate_database,
)

logger = logging.getLogger("src.services.system_recovery_service")

_ACTIVATION_INTENT_FORMAT = "system-recovery-activation-intent-v1"
_RECEIPT_FORMAT = "system-recovery-receipt-v1"
_RECEIPT_FIELDS = {
    "format",
    "outcome",
    "direction",
    "request_id",
    "protection_id",
    "manifest_sha256",
    "binding_digest",
    "plan_sha256",
    "state_digest",
    "generation",
    "control_phase",
    "rollback_attempt",
    "authority",
    "created_at",
}
_RECEIPT_PREDECESSOR = {"completed": "verifying", "rolled_back": "rolling_back"}
_RECEIPT_OUTCOME_DIRECTION = {"completed": ("completed", "target"), "rolled_back": ("rolled_back", "rollback")}
_SWITCH_PLAN_FORMAT = "system-recovery-switch-v1"
# Budget 1024 4-KiB pages per remaining interval (review/accept, protection,
# staging/plans, fence/rollback) for control rows, SQLite journals, small fixed
# switch/intent/receipt documents and directories. The two variable-size plans
# and the protection manifest have separate hard limits. These are admission
# estimates, not reservations against concurrent writers or larger FS blocks.
_BLOCK_BYTES = 4096
_CONTROL_BYTES = 1024 * _BLOCK_BYTES
_COPY_METADATA_FLOOR = 64 * 1024
_SPACE_OVERHEAD_BYTES = _COPY_METADATA_FLOOR + MAX_MANIFEST_BYTES + 2 * _CONTROL_BYTES
_STAGE_OVERHEAD_BYTES = 2 * MAX_PLAN_BYTES + 2 * _CONTROL_BYTES
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_CREATED = 0
# One preview per installation: a second concurrent ``create_review`` is refused,
# never queued, so no second source can be opened while one is being verified.
_REVIEW_LOCK = threading.Lock()


def _invalid(detail: str = "恢复操作参数不合法") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_INVALID_INPUT, detail, 400)


def _stale(detail: str = "恢复状态已变化，请重新获取后再操作") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_STALE_STATE, detail, 409)


def _integrity(detail: str = "恢复内容校验失败") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 422)


def _storage(detail: str = "恢复存储不可安全使用，请联系管理员") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, detail, 500)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _busy(detail: str = "已有恢复或备份操作正在进行") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_BUSY, detail, 409)


def _require_proof_input(admin_username: object, admin_password: object) -> tuple[str, str]:
    """Exact proof input, validated before anything expensive is opened.

    The lone-surrogate case is checked without raising a chained
    ``UnicodeEncodeError`` here, so neither the exception nor its context can keep
    the whole password. An unencodable username is refused here too: SQLite would
    reject it only after the source was opened and an attempt was counted.
    """
    if type(admin_username) is not str or type(admin_password) is not str:
        raise RecoveryAuthError(RECOVERY_AUTH_PROOF_INPUT_INVALID)
    stripped = admin_username.strip()
    if not stripped or not admin_password:
        raise RecoveryAuthError(RECOVERY_AUTH_PROOF_INPUT_INVALID)
    try:
        stripped.encode("utf-8")
        encoded = admin_password.encode("utf-8")
    except UnicodeEncodeError:
        encoded = None
    if encoded is None or len(encoded) > PROOF_MAX_PASSWORD_BYTES:
        raise RecoveryAuthError(RECOVERY_AUTH_PROOF_INPUT_INVALID)
    return stripped, admin_password


def _verify_captured_protection(
    config: AppConfig,
    *,
    request_id: str,
    protection_id: str,
    snapshot: GenerationSnapshot,
    descriptor: ProtectionDescriptor,
    layout: RecoveryLayout,
    guard: WorkGuard,
) -> tuple[str, int, int, int, int]:
    if not isinstance(descriptor, ProtectionDescriptor):
        raise _integrity("保护集描述不合法")
    if descriptor.protection_id != protection_id or descriptor.request_id != request_id:
        raise _integrity("保护集标识与恢复请求不一致")
    if (
        not isinstance(descriptor.manifest_sha256, str)
        or type(descriptor.database_bytes) is not int
        or type(descriptor.file_count) is not int
        or type(descriptor.total_bytes) is not int
        or type(descriptor.stored_bytes) is not int
    ):
        raise _integrity("保护集描述字段不合法")
    guard.check()
    manifest_path = protection_artifact_paths(config, layout, protection_id)[0]
    raw = read_private_bytes(manifest_path, max_bytes=MAX_MANIFEST_BYTES)
    guard.check()
    manifest_sha = _sha(raw)
    if manifest_sha != descriptor.manifest_sha256:
        raise _integrity("保护集清单摘要与捕获结果不一致")
    source = load_protection(
        config,
        protection_id,
        manifest_sha,
        snapshot=snapshot,
        deadline=guard.deadline,
        stop=guard.stop,
        clock=guard.clock,
    )
    try:
        guard.check()
        configured = configured_installation_id(config)
        provenance = source.provenance if isinstance(source.provenance, dict) else {}
        if (
            source.kind != "protection"
            or source.source_id != protection_id
            or source.manifest_sha256 != manifest_sha
            or source.database_logical_name != "database/main.sqlite3"
            or source.configured_installation_id != configured
            or source.installation_id != snapshot.installation_id
            or source.control_id != snapshot.control_id
            or source.generation != snapshot.generation
            or provenance.get("configured_installation_id") != configured
            or provenance.get("installation_id") != snapshot.installation_id
            or provenance.get("control_id") != snapshot.control_id
            or provenance.get("generation") != snapshot.generation
            or provenance.get("counter") != snapshot.counter
        ):
            raise _integrity("保护集来源与可信恢复上下文不一致")
        files = source.files
        if not isinstance(files, dict):
            raise _integrity("保护集文件映射不合法")
        db_keys = [name for name in files if name == "database/main.sqlite3" or name.startswith("database/")]
        if db_keys != ["database/main.sqlite3"]:
            raise _integrity("保护集数据库逻辑项不唯一")
        db_entry = files["database/main.sqlite3"]
        if db_entry.logical_name != "database/main.sqlite3" or db_entry.namespace != "database":
            raise _integrity("保护集数据库条目与可信布局不一致")
        if (
            type(db_entry.byte_count) is not int
            or db_entry.byte_count != source.database_bytes
            or source.database_bytes != descriptor.database_bytes
        ):
            raise _integrity("保护集数据库大小不一致")
        file_count = len(files) - 1
        total_bytes = 0
        for entry in files.values():
            size = entry.byte_count
            if type(size) is not int or size < 0:
                raise _integrity("保护集文件大小不合法")
            total_bytes += size
        if descriptor.file_count != file_count:
            raise _integrity("保护集文件数量不一致")
        if descriptor.total_bytes != total_bytes:
            raise _integrity("保护集总字节数不一致")
        stored_bytes = total_bytes + len(raw)
        if descriptor.stored_bytes != stored_bytes:
            raise _integrity("保护集存储字节数不一致")
        guard.check()
        return manifest_sha, db_entry.byte_count, file_count, total_bytes, stored_bytes
    finally:
        source.close()


def _readonly_sidecar_dir(config: AppConfig, category: str) -> Path:
    """Validate an existing private sidecar directory without creating or repairing it."""
    if category not in {"plans", "protection", "receipts"}:
        raise _storage("恢复辅助目录类别不合法")
    directory = recovery_storage.recovery_root(config) / category
    try:
        with backup_storage._walk_trusted(directory, create=False, final_mode=0o700):
            pass
    except Exception as exc:
        raise _storage("恢复辅助目录不可安全访问") from exc
    return directory


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _attempt_deadline_remaining(attempt: Any) -> float | None:
    """Remaining wall time before a durable rollback attempt deadline, if known."""
    raw = getattr(attempt, "deadline_at", None)
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    remaining = (parsed - datetime.now(timezone.utc)).total_seconds()
    return max(remaining, 0.0)


@dataclass(frozen=True)
class RecoveryReadinessContext:
    direction: str
    database_path: Path
    request_id: str
    binding_digest: str
    state_digest: str
    plan_sha256: str
    generation: str
    source_identity: str
    proof_metadata: TargetAdminProof | None
    previous_admin: RecoveryActor | None


@dataclass(frozen=True)
class RecoveryReadinessProof:
    direction: str
    verified: bool
    binding_digest: str
    state_digest: str
    principal_user_id: int


@dataclass(frozen=True)
class RecoverySecurityCallbacks:
    soft_revoke_agent_credentials: Callable[[sqlite3.Connection], None]
    verify_admin_readiness: Callable[[RecoveryReadinessContext], RecoveryReadinessProof]


@dataclass(frozen=True)
class ActivationPlanPair:
    target: ActivationPlan
    rollback: ActivationPlan
    target_record: Any
    rollback_record: Any
    binding_digest: str


@dataclass(frozen=True)
class StagedSource:
    request_id: str
    source_kind: str
    source_id: str
    manifest_sha256: str
    database_bytes: int
    file_count: int
    total_bytes: int
    h2: H2BudgetState


@dataclass(frozen=True)
class RecoveryOutcome:
    phase: str
    direction: str
    request_id: str
    generation: str | None = None
    receipt_sha256: str | None = None
    rollback_attempt: int | None = None


@dataclass(frozen=True)
class SpaceReport:
    """Space of the volume with the least room left after the peak restore need."""

    device: int
    free_bytes: int
    required_bytes: int


@dataclass(frozen=True)
class ReviewCreation:
    """One published restore review plus the verified preview it was created from."""

    publication: ReviewPublication
    preview: PreviewResult
    space: SpaceReport | None = None


@dataclass(frozen=True)
class _StageInfo:
    request_id: str
    source_kind: str
    source_id: str
    manifest_sha256: str
    database_sha256: str
    database_bytes: int
    files_meta: dict[str, tuple[int, str]]
    logical_names: frozenset[str]
    target_h2: H2BudgetState
    file_count: int
    total_bytes: int


@dataclass(frozen=True)
class _DirSnapshot:
    present: bool
    digest: str | None
    inventory: TreeInventory | None


@dataclass(frozen=True)
class _PreviousTrees:
    db_companions: dict[str, str]
    dirs: dict[str, _DirSnapshot]


def activation_binding_digest(
    *,
    request_id: str,
    target_kind: str,
    target_id: str,
    expected_manifest_sha256: str,
    compatibility_digest: str,
    contract_digest: str,
    installation_id: str,
    control_id: str,
    generation: str,
    counter: int,
    protection_id: str,
    protection_manifest_sha256: str,
) -> str:
    payload = {
        "version": 1,
        "request_id": request_id,
        "target_kind": target_kind,
        "target_id": target_id,
        "expected_manifest_sha256": expected_manifest_sha256,
        "compatibility_digest": compatibility_digest,
        "contract_digest": contract_digest,
        "installation_id": installation_id,
        "control_id": control_id,
        "generation": generation,
        "counter": counter,
        "protection_id": protection_id,
        "protection_manifest_sha256": protection_manifest_sha256,
    }
    return _sha(canonical_bytes(payload))


def _lexists(path: Path) -> bool:
    return os.path.lexists(str(path))


def _lstat(path: Path) -> os.stat_result:
    try:
        return os.lstat(path)
    except OSError as exc:
        raise _storage("恢复路径不可访问") from exc


def _require_regular(path: Path, detail: str = "恢复数据库文件不合法") -> os.stat_result:
    info = _lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _integrity(detail)
    return info


def _require_directory(path: Path, detail: str = "恢复目录不合法") -> os.stat_result:
    info = _lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise _integrity(detail)
    return info


def _relative_for_logical(logical_name: str) -> tuple[str, str | None]:
    if logical_name == "database/main.sqlite3":
        return "database", None
    if logical_name.startswith("logos/"):
        return "logos", logical_name[len("logos/") :]
    if logical_name.startswith("organization-logos/"):
        return "organization_logos", logical_name[len("organization-logos/") :]
    if logical_name.startswith("history/objects/"):
        return "history_objects", logical_name[len("history/objects/") :]
    raise _integrity("恢复来源包含未知逻辑命名空间")


@dataclass(frozen=True)
class _LiveSizes:
    scratch: int
    rollback: int


def _space_amount(size: int, *, round_up: bool) -> str:
    """Use integer hundredths so even a one-byte shortfall remains visible."""
    for unit, scale in (("TiB", 1 << 40), ("GiB", 1 << 30), ("MiB", 1 << 20), ("KiB", 1 << 10)):
        if size >= scale:
            hundredths = (100 * size + (scale - 1 if round_up else 0)) // scale
            return f"{hundredths // 100}.{hundredths % 100:02d} {unit}"
    return f"{size} B"


def _space_shortage(device: int, db: int, scratch: int, free: int, required: int) -> str:
    if device == db:
        role = "数据库所在磁盘"
    elif device == scratch:
        role = "备份目录所在磁盘"
    else:
        role = "上传或历史文件所在磁盘"
    available = _space_amount(free, round_up=False)
    minimum = _space_amount(required, round_up=True)
    return f"{role}的可用空间不足，拒绝恢复：现在可用 {available}，需要至少有 {minimum} 可用"


def _live_database_sizes(active_db: Path) -> _LiveSizes:
    """Match check_interrupted_files: the private copy can replay every companion page."""
    # A checkpoint can move WAL pages into the main file between observations.
    # Read the WAL first so the race can double-count pages, never omit them.
    companions = {}
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            companions[suffix] = os.lstat(Path(f"{active_db}{suffix}")).st_size
        except FileNotFoundError:
            companions[suffix] = 0
        except OSError as exc:
            raise _storage("恢复路径不可访问") from exc
    main = _lstat(active_db)
    if not stat.S_ISREG(main.st_mode):
        raise _storage("恢复路径不可访问")
    return _LiveSizes(
        scratch=main.st_size + companions["-wal"],
        rollback=main.st_size + 2 * sum(companions.values()) + SCRATCH_MARGIN_BYTES,
    )


def _logo_size(path: Path) -> int | None:
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= backup_inventory.MAX_LOGO_BYTES:
        return None
    return info.st_size


def _reference_failure(reason: str) -> SystemRecoveryError:
    logger.warning("recovery preview refused: %s", reason)
    return _integrity("无法核对当前业务文件引用，请稍后重试；如果反复出现，请检查正式记录和 Logo 文件是否缺失或损坏")


def _preview_file_sizes(config: AppConfig, guard: WorkGuard) -> dict[str, int]:
    """Size hints only. Retry a racing inventory once; drained capture remains authoritative."""
    uri = Path(config.db_path).absolute().as_uri() + "?mode=ro"
    history = Path(config.design_history_path)
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=30.0)) as db:
            db.row_factory = sqlite3.Row
            for attempt in range(2):
                guard.check()
                names = set(backup_inventory._project_logos(db))
                names.update(backup_inventory._organization_logos(db))
                sizes = {}
                try:
                    entries = backup_inventory._history_entries(db, history)
                except (SystemBackupError, OSError) as exc:
                    if not attempt:
                        continue
                    if isinstance(exc, OSError):
                        raise _reference_failure("history_io_error") from exc
                    raise
                for logical, relative, count, _ in entries:
                    guard.check()
                    sizes[logical] = count if count is not None else _logo_size(history / relative)
                for logical in names:
                    guard.check()
                    sizes[logical] = _logo_size(Path(config.upload_path) / logical)
                if None not in sizes.values():
                    return sizes
            raise _reference_failure("logo_unreadable")
    except (sqlite3.Error, OSError) as exc:
        raise _storage("当前业务文件大小不可读取") from exc
    except SystemBackupError as exc:
        raise _reference_failure(exc.code) from exc


@dataclass(frozen=True)
class _CopySizes:
    database: int
    # No paths, handles or authority survive a preview. Re-map to the current layout at admission.
    members: tuple[tuple[str, int, int], ...]

    def by_device(self, layout: RecoveryLayout) -> dict[int, int]:
        sizes = {spec.device: 0 for spec in layout.namespaces}
        blocks = dict.fromkeys(sizes, 0)
        for name, size, count in self.members:
            device = layout.spec(name).device
            sizes[device] += size
            blocks[device] += count
        return {dev: size + max(_COPY_METADATA_FLOOR, blocks[dev] * _BLOCK_BYTES) for dev, size in sizes.items()}


def _copy_sizes(database: int, files: Iterable[tuple[str, int]]) -> _CopySizes:
    # One block for the database and each namespace directory; two per file
    # for allocation rounding and directory growth, including history parents.
    sizes = {"database": database, "logos": 0, "organization_logos": 0, "history_objects": 0}
    blocks = dict.fromkeys(sizes, 1)
    for logical, size in files:
        namespace, _ = _relative_for_logical(logical)
        sizes[namespace] += size
        blocks[namespace] += 2
    return _CopySizes(database, tuple((name, size, blocks[name]) for name, size in sizes.items()))


def _target_space_needs(source: VerifiedSource) -> _CopySizes:
    return _copy_sizes(
        source.database_bytes,
        ((item.logical_name, item.byte_count) for item in source.files.values() if item.namespace != "database"),
    )


@dataclass(frozen=True)
class _TargetSize:
    sizes: _CopySizes
    h2: H2BudgetState


def _peak_bytes(first: int, current_reserve: int, second: int, joint_reserve: int) -> int:
    return max(first + current_reserve, second + joint_reserve)


def _logical_from_relative(namespace: str, relative: str) -> str:
    if namespace == "logos":
        return f"logos/{relative}"
    if namespace == "organization_logos":
        return f"organization-logos/{relative}"
    if namespace == "history_objects":
        return f"history/objects/{relative}"
    raise _integrity("恢复命名空间不合法")


def _read_design_states(path: Path, guard: WorkGuard | None = None) -> dict[int, tuple[str, int]]:
    active = guard or WorkGuard()
    active.check()
    try:
        connection = sqlite3.connect(readonly_uri(path), uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise _integrity("设计状态数据库不可读取") from exc

    def progress() -> int:
        if active.stop is not None and active.stop():
            return 1
        if active.deadline is not None and active.clock() > active.deadline:
            return 1
        return 0

    try:
        connection.set_progress_handler(progress, 1000)
        rows = connection.execute(
            "SELECT p.id AS id, s.project_id AS state_id, s.incarnation AS incarnation,"
            " s.revision AS revision FROM project p LEFT JOIN project_design_state s ON s.project_id=p.id"
            " ORDER BY p.id"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc).lower():
            raise _cancelled("设计状态读取被取消或超时") from exc
        raise _integrity("设计状态数据库不可读取") from exc
    except sqlite3.Error as exc:
        raise _integrity("设计状态数据库不可读取") from exc
    finally:
        try:
            connection.set_progress_handler(None, 0)
        except sqlite3.Error:
            pass
        connection.close()
    result: dict[int, tuple[str, int]] = {}
    for pid, state_id, incarnation, revision in rows:
        if state_id is None or not isinstance(incarnation, str) or len(incarnation) != 32:
            raise _integrity("项目在线设计状态损坏")
        if type(revision) is not int or revision < 0:
            raise _integrity("项目在线设计修订号损坏")
        result[int(pid)] = (incarnation, revision)
    return result


def _unrevoked_credentials(path: Path, guard: WorkGuard | None = None) -> int:
    active = guard or WorkGuard()
    active.check()
    try:
        connection = sqlite3.connect(readonly_uri(path), uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise _integrity("Agent 凭据数据库不可读取") from exc

    def progress() -> int:
        if active.stop is not None and active.stop():
            return 1
        if active.deadline is not None and active.clock() > active.deadline:
            return 1
        return 0

    try:
        connection.set_progress_handler(progress, 1000)
        return int(
            connection.execute("SELECT COUNT(*) FROM agent_credential WHERE COALESCE(revoked,0)=0").fetchone()[0]
        )
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc).lower():
            raise _cancelled("Agent 凭据读取被取消或超时") from exc
        raise _integrity("Agent 凭据数据库不可读取") from exc
    except sqlite3.Error as exc:
        raise _integrity("Agent 凭据数据库不可读取") from exc
    finally:
        try:
            connection.set_progress_handler(None, 0)
        except sqlite3.Error:
            pass
        connection.close()


def _step_id(request_id: str, label: str, attempt_no: int = 0) -> str:
    """Deterministic per-attempt step identity: stable across replay of one attempt."""
    return _sha(canonical_bytes({"v": 1, "request_id": request_id, "step": label, "attempt": attempt_no}))[:32]


def _pair_old_generation_id(snapshot_generation: str) -> str:
    return snapshot_generation[:32]


class SystemRecoveryService:
    """Typed C core bound to a real B capability/lock session and injected D hooks."""

    def __init__(
        self,
        config: AppConfig,
        *,
        session: Any,
        control: SystemRecoveryControl,
        callbacks: RecoverySecurityCallbacks,
        clock: Callable[[], float] | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> None:
        if not isinstance(callbacks, RecoverySecurityCallbacks):
            raise _invalid("缺少恢复安全回调")
        if not callable(callbacks.soft_revoke_agent_credentials) or not callable(callbacks.verify_admin_readiness):
            raise _invalid("恢复安全回调不可调用")
        if session is None or getattr(session, "provider", None) is None or getattr(session, "mode", None) != "normal":
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "当前启动会话不能执行恢复", 409)
        self._config = config
        self._session = session
        self._control = control
        self._callbacks = callbacks
        self._clock = clock or time.monotonic
        self._stop = stop
        self._protections: dict[str, tuple[ProtectionDescriptor, Any]] = {}
        self._stages: dict[str, _StageInfo] = {}
        self._plans: dict[str, ActivationPlanPair] = {}
        self._pre_trees: dict[str, _PreviousTrees] = {}

    # --- common validation ------------------------------------------------

    def _require_ready(self) -> None:
        try:
            self._session.require_recovery_capability()
        except RecoveryCapabilityUnavailable as exc:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复能力不可用", 409) from exc

    def _guard(
        self,
        phase: str,
        *,
        overall_deadline: float | None = None,
        stop: Callable[[], bool] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> WorkGuard:
        return phase_guard(
            phase,
            overall_deadline=overall_deadline,
            stop=stop if stop is not None else self._stop,
            clock=clock or self._clock,
        )

    def _switch_guard(self, overall_deadline: float | None = None) -> WorkGuard:
        return self._guard("switch", overall_deadline=overall_deadline)

    def _verify_guard(self, overall_deadline: float | None = None) -> WorkGuard:
        return self._guard("verify", overall_deadline=overall_deadline)

    def _io_kwargs(self, guard: WorkGuard) -> dict[str, Any]:
        return {"deadline": guard.deadline, "stop": guard.stop, "clock": guard.clock}

    def _request(self, request_id: str):
        if not is_hex_id(request_id, 32):
            raise _invalid("恢复请求标识不合法")
        return self._control.get_request(request_id)

    def _control_target_proof(self, request_id: str) -> TargetAdminProof:
        try:
            return self._control.get_request_target_proof(request_id)
        except SystemRecoveryError as exc:
            if exc.code == SYSTEM_RECOVERY_NOT_FOUND:
                raise _stale("恢复请求目标管理员信息缺失") from exc
            raise

    def _validate_actor(self, view, previous_admin: RecoveryActor) -> None:
        if not isinstance(previous_admin, RecoveryActor):
            raise _invalid("原管理员身份不合法")
        if (
            previous_admin.user_id != view.actor_user_id
            or previous_admin.username != view.actor_username
            or previous_admin.auth_version != view.actor_auth_version
            or previous_admin.generation != view.generation
        ):
            raise _stale("原管理员授权与恢复请求不一致")

    def _validate_target_proof(self, view, proof: TargetAdminProof) -> None:
        if not isinstance(proof, TargetAdminProof):
            raise _invalid("目标管理员证明不合法")
        stored = self._control_target_proof(view.request_id)
        if (
            proof.target_user_id != stored.target_user_id
            or proof.target_username != stored.target_username
            or proof.verified_at != stored.verified_at
        ):
            raise _stale("目标管理员证明与恢复请求不一致")

    # --- review creation -------------------------------------------------

    def _require_current_admin(self, actor: RecoveryActor) -> None:
        """Read the actor's live row: username, auth_version and admin flag must match."""
        # ``as_uri`` escapes "#", "?" and "%", which would otherwise select another file.
        uri = Path(os.path.abspath(self._config.db_path)).as_uri() + "?mode=ro"
        try:
            connection = sqlite3.connect(uri, uri=True, timeout=30.0)
        except sqlite3.Error as exc:
            raise _storage("管理员账户数据库不可读取") from exc
        try:
            row = connection.execute(
                "SELECT username, auth_version, is_admin FROM user WHERE id = ?", (actor.user_id,)
            ).fetchone()
        except sqlite3.Error as exc:
            raise _storage("管理员账户数据库不可读取") from exc
        finally:
            connection.close()
        if row is None:
            raise _stale("当前管理员会话已失效")
        username, auth_version, is_admin = row
        if username != actor.username or auth_version != actor.auth_version or is_admin not in (1, True):
            raise _stale("当前管理员会话已失效")

    def create_review(
        self,
        actor: RecoveryActor,
        *,
        target_kind: str,
        target_id: str,
        expected_manifest_sha256: str,
        compatibility_digest: str,
        contract_digest: str,
        admin_username: str,
        admin_password: str,
    ) -> ReviewCreation:
        """Open the selected source, prove the backup-era admin, then publish one review.

        The source stays open until ``publish_review`` returns; the current
        administrator is re-checked right before that publication. The proof holds
        no actor or source, so the binding exists only through this call's single
        set of local values.
        """
        self._require_ready()
        _control_validate_actor(actor)
        _control_validate_target_fields(
            target_kind, target_id, expected_manifest_sha256, compatibility_digest, contract_digest
        )
        username, password = _require_proof_input(admin_username, admin_password)
        if not _REVIEW_LOCK.acquire(blocking=False):
            raise _busy("已有恢复确认正在进行")
        ticket = None
        try:
            # A drain must wait for this preview, also when its client has gone.
            controller = system_maintenance.active_controller()
            if controller is not None:
                try:
                    ticket = controller.open_child_for_current("recovery_preview")
                except system_maintenance.AdmissionClosed as exc:
                    raise _busy("已有恢复操作正在进行") from exc
            with backup_guard.recovery_preview_slot():
                # Checked after the slot is taken: a backup claim sees the slot or is seen here.
                if self._control.full_backup_active():
                    raise _busy()
                return self._create_review_locked(
                    actor,
                    target_kind=target_kind,
                    target_id=target_id,
                    expected_manifest_sha256=expected_manifest_sha256,
                    compatibility_digest=compatibility_digest,
                    contract_digest=contract_digest,
                    username=username,
                    password=password,
                )
        except sqlite3.Error as exc:
            raise _storage("恢复预览数据库不可读取") from exc
        finally:
            if ticket is not None:
                ticket.close()
            _REVIEW_LOCK.release()

    def _create_review_locked(
        self,
        actor: RecoveryActor,
        *,
        target_kind: str,
        target_id: str,
        expected_manifest_sha256: str,
        compatibility_digest: str,
        contract_digest: str,
        username: str,
        password: str,
    ) -> ReviewCreation:
        guard = self._guard("preflight")
        guard.check()
        snapshot = self._session.provider.snapshot()
        if actor.generation != snapshot.generation:
            raise SystemRecoveryError(
                SYSTEM_RECOVERY_GENERATION_MISMATCH, "系统恢复代际已变化，请重新确认后再操作", 409
            )
        if self._control.maintenance_status() != "normal":
            raise _busy("已有恢复操作正在进行")
        self._require_current_admin(actor)
        self._control.check_proof_allowed(actor.user_id)
        source = resolve_review_source(
            self._config,
            control=self._control,
            target_kind=target_kind,
            target_id=target_id,
            expected_manifest_sha256=expected_manifest_sha256,
            snapshot=snapshot,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
        publication = None
        try:
            space: SpaceReport
            target: _TargetSize

            def _before_copy() -> None:
                nonlocal space, target
                space, target = self._require_restore_peak_room(source, guard)

            proof: dict[str, TargetAdminProof] = {}

            def _inspect(connection: sqlite3.Connection) -> None:
                context = TargetProofSourceContext(
                    actor=actor,
                    expected_generation=snapshot,
                    target_kind=target_kind,
                    target_id=target_id,
                    expected_manifest_sha256=expected_manifest_sha256,
                    reserved_admin_username=self._config.admin.username,
                )
                proof["value"] = verify_target_admin_proof(
                    connection,
                    username=username,
                    password=password,
                    context=context,
                    control=self._control,
                )

            preview = preview_recovery_source(
                self._config,
                target_kind=target_kind,
                target_id=target_id,
                expected_manifest_sha256=expected_manifest_sha256,
                snapshot=snapshot,
                deadline=guard.deadline,
                stop=guard.stop,
                clock=guard.clock,
                phase=None,
                source=source,
                before_copy=_before_copy,
                inspect=_inspect,
            )
            guard.check()
            self._require_current_admin(actor)
            # Preview and coordinator use different service objects. Carry only
            # bounded size hints on their shared boot session, never source trust.
            estimates = dict(getattr(self._session, "_recovery_sizes", {}))
            estimates[expected_manifest_sha256] = target
            if len(estimates) > MAX_GLOBAL_REVIEWS:
                estimates.pop(next(iter(estimates)))
            self._session._recovery_sizes = estimates
            publication = self._control.publish_review(
                actor,
                target_kind=target_kind,
                target_id=target_id,
                expected_manifest_sha256=expected_manifest_sha256,
                compatibility_digest=compatibility_digest,
                contract_digest=contract_digest,
                proof=proof["value"],
            )
            return ReviewCreation(publication=publication, preview=preview, space=space)
        finally:
            try:
                source.close()
            except BaseException:
                if publication is not None:
                    # The caller never learns this review, so it must not keep the source pinned.
                    with contextlib.suppress(Exception):
                        self._control.cancel_review(publication.review.review_id, actor)
                raise

    # --- protection / stage / plans --------------------------------------

    def _descriptor_from_manifest(self, manifest: dict[str, Any], manifest_sha: str) -> ProtectionDescriptor:
        file_total = sum(int(item["byte_count"]) for item in manifest["files"])
        db_bytes = int(manifest["database"]["bytes"])
        total = db_bytes + file_total
        return ProtectionDescriptor(
            protection_id=manifest["protection_id"],
            request_id=manifest["request_id"],
            manifest_sha256=manifest_sha,
            database_bytes=db_bytes,
            file_count=len(manifest["files"]),
            total_bytes=total,
            stored_bytes=total,
        )

    def _protection_for_request(
        self, request_id: str, guard: WorkGuard | None = None
    ) -> tuple[ProtectionDescriptor, Any]:
        active = guard or WorkGuard()
        active.check()
        trusted = current_trusted_snapshot(self._config, active)
        protection_id, manifest_sha, manifest, manifest_snapshot = read_request_protection_metadata(
            self._config, request_id, guard=active
        )
        if manifest["request_id"] != request_id:
            raise _integrity("保护集与请求不匹配")
        prov = manifest["provenance"]
        if prov["configured_installation_id"] != configured_installation_id(self._config):
            raise _integrity("保护集不属于当前安装")
        if prov["installation_id"] != trusted.installation_id or prov["control_id"] != trusted.control_id:
            raise _integrity("保护集安装身份与当前锚点不一致")
        if prov["counter"] > trusted.counter:
            raise _integrity("保护集代际计数晚于当前可信快照")
        if prov["counter"] == trusted.counter and prov["generation"] != trusted.generation:
            raise _integrity("保护集同代际标识与可信快照不一致")
        if prov["counter"] < trusted.counter and prov["generation"] == trusted.generation:
            raise _integrity("保护集历史代际标识与当前代际重复")
        descriptor = self._descriptor_from_manifest(manifest, manifest_sha)
        cached = self._protections.get(request_id)
        if cached is not None and cached[0] == descriptor and cached[1] == manifest_snapshot:
            return descriptor, manifest_snapshot
        active.check()
        loaded = load_protection(
            self._config,
            protection_id,
            manifest_sha,
            snapshot=trusted,
            deadline=active.deadline,
            stop=active.stop,
            clock=active.clock,
        )
        loaded.close()
        self._protections[request_id] = (descriptor, manifest_snapshot)
        return descriptor, manifest_snapshot

    def create_pre_protection(self, request_id: str) -> ProtectionDescriptor:
        self._require_ready()
        overall_deadline = self._clock() + PHASE_SECONDS["overall"]
        preflight = self._guard("preflight", overall_deadline=overall_deadline)
        preflight.check()
        view = self._request(request_id)
        if view.phase != "quiescent":
            raise _stale("只有已静默的恢复请求可以创建保护集")
        snapshot = self._session.provider.snapshot()
        if view.generation != snapshot.generation:
            raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复请求代际与当前代际不一致", 409)
        layout = build_layout(self._config)
        active_db = Path(self._config.db_path)
        _require_regular(active_db)
        runtime_fp = runtime_schema_fingerprint(self._config, guard=preflight)
        current_report = verify_candidate_database(
            active_db,
            expected_schema_fingerprint=runtime_fp,
            deadline=preflight.deadline,
            stop=preflight.stop,
            clock=preflight.clock,
        )
        preflight.check()
        try:
            inventory = capture_inventory(
                active_db,
                self._config,
                limits=BackupLimits(max_active_projects=100000),
                stop=preflight.stop,
                deadline=preflight.deadline,
                clock=preflight.clock,
            )
        except sqlite3.Error as exc:
            raise _storage("当前业务文件大小不可读取") from exc
        except SystemBackupError as exc:
            raise _integrity("当前业务引用文件缺失或校验失败") from exc
        retained = self._control.count_retained_pairs_for_admission(request_id)
        live = self._require_scratch_room()
        protection = _copy_sizes(live.scratch, ((item.logical_name, item.byte_count) for item in inventory.files))
        target = getattr(self._session, "_recovery_sizes", {}).get(view.expected_manifest_sha256)
        self._check_peak(layout, live, protection, current_report.h2, target, retained=retained, preview=False)
        protection_id = derive_protection_id(
            request_id=request_id,
            installation_id=snapshot.installation_id,
            control_id=snapshot.control_id,
            generation=snapshot.generation,
            counter=snapshot.counter,
        )
        preflight.check()
        require_protection_artifacts_absent(self._config, layout, protection_id, guard=preflight)
        artifact = self._control.register_protection_intent(request_id)
        if (
            artifact.protection_id != protection_id
            or artifact.request_id != request_id
            or artifact.state != "intent"
            or artifact.installation_id != snapshot.installation_id
            or artifact.control_id != snapshot.control_id
            or artifact.pre_counter != snapshot.counter
            or artifact.pre_generation != snapshot.generation
        ):
            raise _integrity("保护集意图登记与可信上下文不一致")
        protection_guard = self._guard("protection", overall_deadline=overall_deadline)
        protection_guard.check()
        require_protection_artifacts_absent(self._config, layout, protection_id, guard=protection_guard)
        descriptor = capture_protection(
            self._config,
            request_id=request_id,
            protection_id=protection_id,
            snapshot=snapshot,
            deadline=protection_guard.deadline,
            stop=protection_guard.stop,
            clock=protection_guard.clock,
        )
        protection_guard.check()
        manifest_sha256, database_bytes, file_count, total_bytes, stored_bytes = _verify_captured_protection(
            self._config,
            request_id=request_id,
            protection_id=protection_id,
            snapshot=snapshot,
            descriptor=descriptor,
            layout=layout,
            guard=protection_guard,
        )
        protection_guard.check()
        self._control.complete_protection(
            request_id,
            protection_id=protection_id,
            manifest_sha256=manifest_sha256,
            database_bytes=database_bytes,
            file_count=file_count,
            total_bytes=total_bytes,
            stored_bytes=stored_bytes,
        )
        self._protections[request_id] = (descriptor, snapshot)
        return descriptor

    def _free_bytes_for_layout(self, layout: RecoveryLayout) -> dict[int, int]:
        free: dict[int, int] = {}
        for spec in layout.namespaces:
            device = spec.device
            if device in free:
                continue
            path = spec.parent
            if not path.exists():
                path = path.parent
            if not path.exists():
                path = spec.active.parent
            free[device] = directory_free_bytes(path)
        return free

    def stage_target(self, request_id: str) -> StagedSource:
        self._require_ready()
        overall_deadline = self._clock() + PHASE_SECONDS["overall"]
        guard = self._guard("stage", overall_deadline=overall_deadline)
        guard.check()
        view = self._request(request_id)
        if view.phase != "protection_verified":
            raise _stale("只有保护已验证的恢复请求可以暂存目标")
        authority = self._control.read_request_source_authority(request_id)
        protection, snapshot = self._protection_for_request(request_id, guard)
        provider_snapshot = self._session.provider.snapshot()
        if provider_snapshot != snapshot:
            raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际已变化，请重新验证", 409)
        if not (authority.snapshot == snapshot) or not (authority.snapshot == provider_snapshot):
            raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际已变化，请重新验证", 409)
        layout = build_layout(self._config)
        stage_db = layout.db.artifact_path("stage", request_id)
        stage_dirs = {
            kind: layout.spec(kind).artifact_path("stage", request_id)
            for kind in ("logos", "organization_logos", "history_objects")
        }
        if _lexists(stage_db) or any(_lexists(path) for path in stage_dirs.values()):
            raise _stale("目标暂存产物已存在")
        protection_db = layout.db.artifact_path("protection", protection.protection_id)
        runtime_fp = database_schema_fingerprint(protection_db, guard=guard)
        source = resolve_request_source(
            self._config,
            authority,
            control=self._control,
            snapshot=snapshot,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
        try:
            retained = self._control.count_retained_pairs_for_admission(request_id)
            preview = preview_recovery_source(
                self._config,
                target_kind=view.target_kind,
                target_id=view.target_id,
                expected_manifest_sha256=view.expected_manifest_sha256,
                snapshot=snapshot,
                runtime_fingerprint=runtime_fp,
                deadline=guard.deadline,
                stop=guard.stop,
                clock=guard.clock,
                phase=None,
                source=source,
            )
            guard.check()
            current_report = verify_candidate_database(
                protection_db,
                expected_schema_fingerprint=runtime_fp,
                deadline=guard.deadline,
                stop=guard.stop,
                clock=guard.clock,
                phase=None,
            )
            reserve = h2_admission_reserve(current_report.h2, preview.report.h2)
            self._check_remaining(layout, retained, reserve.reserve_bytes, target=_target_space_needs(source))
            guard.check()
            copy_file_verified(
                source.files["database/main.sqlite3"].source_path,
                stage_db,
                expected_sha256=source.database_sha256,
                expected_bytes=source.database_bytes,
                deadline=guard.deadline,
                stop=guard.stop,
                clock=guard.clock,
            )
            for kind in ("logos", "organization_logos", "history_objects"):
                directory = stage_dirs[kind]
                try:
                    os.mkdir(directory, 0o700)
                except OSError as exc:
                    raise _storage("无法创建目标暂存目录") from exc
                fsync_directory(directory.parent)
            files_meta: dict[str, tuple[int, str]] = {}
            for logical, item in sorted(source.files.items()):
                if logical == "database/main.sqlite3":
                    continue
                guard.check()
                kind, relative = _relative_for_logical(logical)
                if relative is None:
                    raise _integrity()
                target = stage_dirs[kind] / relative
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.parent != stage_dirs[kind]:
                        os.chmod(target.parent, 0o700)
                except OSError as exc:
                    raise _storage("无法创建目标暂存子目录") from exc
                copy_file_verified(
                    item.source_path,
                    target,
                    expected_sha256=item.sha256,
                    expected_bytes=item.byte_count,
                    deadline=guard.deadline,
                    stop=guard.stop,
                    clock=guard.clock,
                )
                fsync_directory(target.parent)
                files_meta[logical] = (item.byte_count, item.sha256)
            for directory in stage_dirs.values():
                fsync_directory(directory)
            for companion in ("-wal", "-shm", "-journal"):
                if _lexists(layout.db.artifact_path("stage", request_id, companion=companion)):
                    raise _integrity("暂存数据库包含不允许的伴随文件")
            staged_report = verify_candidate_database(
                stage_db,
                expected_schema_fingerprint=runtime_fp,
                source_logical_names=set(source.files),
                deadline=guard.deadline,
                stop=guard.stop,
                clock=guard.clock,
                phase=None,
            )
            if (
                staged_report.database_sha256 != source.database_sha256
                or staged_report.database_bytes != source.database_bytes
            ):
                raise _integrity("暂存数据库与来源不一致")
            self._verify_target_trees(layout, request_id, files_meta, stage_kind=True, guard=guard)
            stage_info = _StageInfo(
                request_id=request_id,
                source_kind=source.kind,
                source_id=source.source_id,
                manifest_sha256=source.manifest_sha256,
                database_sha256=source.database_sha256,
                database_bytes=source.database_bytes,
                files_meta=files_meta,
                logical_names=frozenset(source.files),
                target_h2=preview.report.h2,
                file_count=len(files_meta),
                total_bytes=source.database_bytes + sum(item[0] for item in files_meta.values()),
            )
            self._stages[request_id] = stage_info
        finally:
            source.close()
        self._control.publish_staged_verified(authority)
        return StagedSource(
            request_id=request_id,
            source_kind=stage_info.source_kind,
            source_id=stage_info.source_id,
            manifest_sha256=stage_info.manifest_sha256,
            database_bytes=stage_info.database_bytes,
            file_count=stage_info.file_count,
            total_bytes=stage_info.total_bytes,
            h2=stage_info.target_h2,
        )

    def _load_stage_info_from_disk(
        self, layout: RecoveryLayout, request_id: str, guard: WorkGuard | None = None
    ) -> _StageInfo:
        active = guard or WorkGuard()
        active.check()
        stage_db = layout.db.artifact_path("stage", request_id)
        _require_regular(stage_db, "暂存数据库缺失")
        runtime_fp = runtime_schema_fingerprint(self._config, guard=active)
        files_meta: dict[str, tuple[int, str]] = {}
        logical_names: set[str] = {"database/main.sqlite3"}
        total_files = 0
        for kind in ("logos", "organization_logos", "history_objects"):
            active.check()
            directory = layout.spec(kind).artifact_path("stage", request_id)
            _require_directory(directory, "暂存命名空间目录缺失")
            inventory = scan_tree(
                directory,
                deadline=active.deadline,
                stop=active.stop,
                clock=active.clock,
            )
            for item in inventory.files:
                logical = _logical_from_relative(kind, item.relative_path)
                files_meta[logical] = (item.byte_count, item.sha256)
                logical_names.add(logical)
                total_files += 1
        report = verify_candidate_database(
            stage_db,
            expected_schema_fingerprint=runtime_fp,
            source_logical_names=logical_names,
            deadline=active.deadline,
            stop=active.stop,
            clock=active.clock,
            phase=None,
        )
        for companion in ("-wal", "-shm", "-journal"):
            if _lexists(layout.db.artifact_path("stage", request_id, companion=companion)):
                raise _integrity("暂存数据库包含不允许的伴随文件")
        view = self._request(request_id)
        return _StageInfo(
            request_id=request_id,
            source_kind=view.target_kind,
            source_id=view.target_id,
            manifest_sha256=view.expected_manifest_sha256,
            database_sha256=report.database_sha256,
            database_bytes=report.database_bytes,
            files_meta=files_meta,
            logical_names=frozenset(logical_names),
            target_h2=report.h2,
            file_count=total_files,
            total_bytes=report.database_bytes + sum(item[0] for item in files_meta.values()),
        )

    def _ensure_stage_info(self, request_id: str, guard: WorkGuard | None = None) -> _StageInfo:
        info = self._stages.get(request_id)
        if info is not None:
            return info
        layout = build_layout(self._config)
        info = self._load_stage_info_from_disk(layout, request_id, guard)
        self._stages[request_id] = info
        return info

    def _write_plan_sidecar(self, plan: ActivationPlan) -> None:
        directory = sidecar_directory(self._config, "plans")
        path = directory / f"{plan.plan_id}.json"
        payload = plan.to_bytes()
        if _lexists(path):
            existing = read_private_bytes(path, max_bytes=MAX_PLAN_BYTES)
            if existing != payload:
                raise _stale("激活计划边车已存在且内容不一致")
            return
        write_immutable_file(path, payload, scratch=sidecar_directory(self._config, "scratch"))

    def _validate_plan_record(self, request_id: str, kind: str, record: Any) -> None:
        if not isinstance(record, ActivationPlanRecord):
            raise _integrity("激活计划记录类型不合法")
        if record.request_id != request_id or record.plan_kind != kind:
            raise _integrity("激活计划记录归属不一致")
        if (
            not is_hex_id(record.plan_id, 32)
            or not is_hex_id(record.plan_sha256, 64)
            or not is_hex_id(record.binding_digest, 64)
            or not is_hex_id(record.descriptor_sha256, 64)
            or type(record.byte_length) is not int
            or not 1 <= record.byte_length <= MAX_PLAN_BYTES
        ):
            raise _integrity("激活计划记录字段不合法")
        descriptor = ActivationPlanDescriptor(
            plan_kind=kind,
            plan_id=record.plan_id,
            plan_sha256=record.plan_sha256,
            byte_length=record.byte_length,
            binding_digest=record.binding_digest,
        )
        if record.descriptor_sha256 != plan_descriptor_digest(descriptor):
            raise _integrity("激活计划描述摘要不一致")

    def _activation_binding(
        self, request_id: str, view: Any, protection: ProtectionDescriptor, snapshot: GenerationSnapshot
    ) -> str:
        return activation_binding_digest(
            request_id=request_id,
            target_kind=view.target_kind,
            target_id=view.target_id,
            expected_manifest_sha256=view.expected_manifest_sha256,
            compatibility_digest=view.compatibility_digest,
            contract_digest=view.contract_digest,
            installation_id=snapshot.installation_id,
            control_id=snapshot.control_id,
            generation=snapshot.generation,
            counter=snapshot.counter,
            protection_id=protection.protection_id,
            protection_manifest_sha256=protection.manifest_sha256,
        )

    def _load_plan_pair(
        self, request_id: str, *, expected_binding: str | None = None, cache: bool = True
    ) -> ActivationPlanPair:
        """Load and validate both durable plan records and uncached sidecars."""
        records = self._control.list_activation_plans(request_id)
        if len(records) != 2:
            raise SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, "激活计划尚未完整记录", 409)
        by_kind: dict[str, ActivationPlanRecord] = {}
        for record in records:
            if not isinstance(record, ActivationPlanRecord) or record.plan_kind not in {"target", "rollback"}:
                raise _integrity("激活计划方向不完整")
            if record.plan_kind in by_kind:
                raise _integrity("激活计划方向重复")
            by_kind[record.plan_kind] = record
        if set(by_kind) != {"target", "rollback"}:
            raise _integrity("激活计划方向不完整")
        plans: dict[str, ActivationPlan] = {}
        directory = _readonly_sidecar_dir(self._config, "plans")
        for kind in ("target", "rollback"):
            record = by_kind[kind]
            self._validate_plan_record(request_id, kind, record)
            path = directory / f"{record.plan_id}.json"
            raw = read_private_bytes(path, max_bytes=MAX_PLAN_BYTES)
            if _sha(raw) != record.plan_sha256 or len(raw) != record.byte_length:
                raise _integrity("激活计划边车摘要不一致")
            try:
                plan = parse_activation_plan(raw)
            except ActivationPlanError as exc:
                raise _integrity("激活计划无法解析") from exc
            if (
                plan.plan_kind != kind
                or plan.request_id != request_id
                or plan.plan_id != record.plan_id
                or plan.sha256 != record.plan_sha256
                or plan.binding_digest != record.binding_digest
            ):
                raise _integrity("激活计划与记录不一致")
            if expected_binding is not None and plan.binding_digest != expected_binding:
                raise _integrity("激活计划绑定与恢复请求不一致")
            plans[kind] = plan
        if plans["target"].binding_digest != plans["rollback"].binding_digest:
            raise _integrity("目标与回滚激活计划绑定不一致")
        pair = ActivationPlanPair(
            target=plans["target"],
            rollback=plans["rollback"],
            target_record=by_kind["target"],
            rollback_record=by_kind["rollback"],
            binding_digest=plans["target"].binding_digest,
        )
        if cache:
            self._plans[request_id] = pair
        return pair

    def prepare_activation_plans(self, request_id: str) -> ActivationPlanPair:
        self._require_ready()
        guard = self._guard("preflight")
        guard.check()
        view = self._request(request_id)
        if view.phase != "staged_verified":
            raise _stale("只有目标已验证的恢复请求可以固定激活计划")
        protection, snapshot = self._protection_for_request(request_id, guard)
        binding = self._activation_binding(request_id, view, protection, snapshot)
        existing = self._control.list_activation_plans(request_id)
        if len(existing) == 2:
            return self._load_plan_pair(request_id, expected_binding=binding)
        if existing:
            raise _stale("激活计划记录不完整")
        layout = build_layout(self._config)
        protection_db = layout.db.artifact_path("protection", protection.protection_id)
        pre_states = _read_design_states(protection_db, guard)
        target_states = _read_design_states(layout.db.artifact_path("stage", request_id), guard)
        try:
            target_plan, rollback_plan = build_activation_plans(
                request_id, pre_states, target_states, binding_digest=binding
            )
        except ActivationPlanError as exc:
            raise _integrity("无法生成合法激活计划") from exc
        for plan in (target_plan, rollback_plan):
            self._write_plan_sidecar(plan)
        target_record = self._control.record_activation_plan(
            request_id,
            ActivationPlanDescriptor(
                plan_kind="target",
                plan_id=target_plan.plan_id,
                plan_sha256=target_plan.sha256,
                byte_length=len(target_plan.to_bytes()),
                binding_digest=binding,
            ),
        )
        rollback_record = self._control.record_activation_plan(
            request_id,
            ActivationPlanDescriptor(
                plan_kind="rollback",
                plan_id=rollback_plan.plan_id,
                plan_sha256=rollback_plan.sha256,
                byte_length=len(rollback_plan.to_bytes()),
                binding_digest=binding,
            ),
        )
        pair = ActivationPlanPair(
            target=target_plan,
            rollback=rollback_plan,
            target_record=target_record,
            rollback_record=rollback_record,
            binding_digest=binding,
        )
        self._plans[request_id] = pair
        return pair

    # --- file/tree helpers ------------------------------------------------

    def _verify_target_trees(
        self,
        layout: RecoveryLayout,
        request_id: str,
        files_meta: dict[str, tuple[int, str]],
        *,
        stage_kind: bool,
        guard: WorkGuard | None = None,
    ) -> None:
        active = guard or WorkGuard()
        expected_by_namespace: dict[str, dict[str, tuple[int, str]]] = {
            "logos": {},
            "organization_logos": {},
            "history_objects": {},
        }
        for logical, meta in files_meta.items():
            kind, relative = _relative_for_logical(logical)
            if relative is None:
                continue
            expected_by_namespace[kind][relative] = meta
        for kind in ("logos", "organization_logos", "history_objects"):
            active.check()
            spec = layout.spec(kind)
            directory = spec.artifact_path("stage", request_id) if stage_kind else spec.active
            _require_directory(directory)
            inventory = scan_tree(
                directory,
                deadline=active.deadline,
                stop=active.stop,
                clock=active.clock,
            )
            expected = expected_by_namespace[kind]
            if len(inventory.files) != len(expected):
                raise _integrity("恢复目标命名空间文件集合不一致")
            for item in inventory.files:
                target = expected.get(item.relative_path)
                if target is None or item.byte_count != target[0] or item.sha256 != target[1]:
                    raise _integrity("恢复目标命名空间文件校验失败")

    def _hash_companion(self, path: Path, guard: WorkGuard | None = None) -> str:
        active = guard or WorkGuard()
        digest, _size = hash_file_stream(
            path,
            max_bytes=MAX_DB_BYTES,
            deadline=active.deadline,
            stop=active.stop,
            clock=active.clock,
        )
        return digest

    def _snapshot_previous_trees(self, layout: RecoveryLayout, guard: WorkGuard | None = None) -> _PreviousTrees:
        active = guard or WorkGuard()
        active.check()
        companions: dict[str, str] = {}
        for suffix in ("-wal", "-shm", "-journal"):
            path = Path(str(layout.db.active) + suffix)
            if _lexists(path):
                _require_regular(path, "数据库伴随文件不合法")
                companions[suffix] = self._hash_companion(path, active)
        dirs: dict[str, _DirSnapshot] = {}
        for kind in ("logos", "organization_logos", "history_objects"):
            active.check()
            active_dir = layout.spec(kind).active
            if _lexists(active_dir):
                _require_directory(active_dir)
                inventory = scan_tree(
                    active_dir,
                    deadline=active.deadline,
                    stop=active.stop,
                    clock=active.clock,
                )
                dirs[kind] = _DirSnapshot(present=True, digest=inventory.digest, inventory=inventory)
            else:
                dirs[kind] = _DirSnapshot(present=False, digest=None, inventory=None)
        return _PreviousTrees(db_companions=companions, dirs=dirs)

    def _verify_previous_dirs(
        self,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        *,
        guard: WorkGuard | None = None,
        lineage: str | None = None,
        rollback_plan: ActivationPlan | None = None,
        companions_proven: bool = False,
    ) -> None:
        active = guard or WorkGuard()
        for kind in ("logos", "organization_logos", "history_objects"):
            active.check()
            snap = previous.dirs[kind]
            active_dir = layout.spec(kind).active
            if snap.present:
                _require_directory(active_dir)
                inventory = scan_tree(
                    active_dir,
                    deadline=active.deadline,
                    stop=active.stop,
                    clock=active.clock,
                )
                if inventory.digest != snap.digest:
                    raise _integrity("回滚后的旧命名空间内容不一致")
            elif _lexists(active_dir):
                raise _integrity("回滚后的旧命名空间不应存在")
        if companions_proven:
            return
        observed: dict[str, str | None] = {}
        extra: list[str] = []
        for suffix in ("-wal", "-shm", "-journal"):
            active.check()
            active_comp = Path(str(layout.db.active) + suffix)
            if not _lexists(active_comp):
                if suffix in previous.db_companions:
                    observed[suffix] = None
                continue
            _require_regular(active_comp)
            digest = self._hash_companion(active_comp, active)
            if suffix in previous.db_companions:
                observed[suffix] = digest
            else:
                extra.append(suffix)
        mismatched = [suffix for suffix, digest in previous.db_companions.items() if observed.get(suffix) != digest]
        if mismatched or extra:
            # A committed fixed rollback transform may checkpoint, replace or
            # create SQLite sidecars; only the independently verified transformed
            # database state can authorize such companion changes.
            if self._active_matches_rollback_states(
                layout, rollback_plan, active, committed_here=lineage == "rollback"
            ):
                return
            if extra:
                raise _integrity("回滚后的数据库存在未记录伴随产物")
            missing = [suffix for suffix in mismatched if observed.get(suffix) is None]
            if missing:
                raise _integrity("回滚后的数据库伴随文件缺失")
            raise _integrity("回滚后的数据库伴随文件不一致")

    def _attempt_no(self, request_id: str) -> int:
        attempts = self._control.list_attempts(request_id)
        if not attempts:
            return 0
        return int(attempts[-1].attempt_no)

    def _prior_step_intents(
        self, request_id: str, resource_kind: str, action: str, label: str, attempt_no: int
    ) -> list[Any]:
        intents = self._control.list_switch_intents(request_id)
        candidate_ids = {_step_id(request_id, label, number) for number in range(0, attempt_no + 1)}
        return [
            item
            for item in intents
            if item.step_id in candidate_ids and item.resource_kind == resource_kind and item.action == action
        ]

    def _reconcile_prior_step(
        self,
        request_id: str,
        resource_kind: str,
        action: str,
        label: str,
        *,
        source: Path,
        target: Path,
        attempt_no: int,
        guard: WorkGuard,
    ) -> str:
        """Inspect recorded intents for this logical step; never guess from existence alone."""
        intents = self._control.list_switch_intents(request_id)
        candidate_ids = {_step_id(request_id, label, number) for number in range(0, attempt_no + 1)}
        prior = [
            item
            for item in intents
            if item.step_id in candidate_ids and item.resource_kind == resource_kind and item.action == action
        ]
        source_exists = _lexists(source)
        target_exists = _lexists(target)
        if not source_exists and not target_exists:
            raise _integrity("切换资源状态缺失")
        if source_exists and target_exists:
            raise _integrity("切换资源路径状态存在歧义")
        if target_exists:
            target_identity = path_identity(target)
            verified_prior = [item for item in prior if item.result_code == "verified"]
            if verified_prior:
                if all(item.expected_identity_sha256 == target_identity for item in verified_prior):
                    return "done"
                raise _integrity("切换步骤记录与目标资源身份不一致")
            matched = [item for item in prior if item.expected_identity_sha256 == target_identity]
            if not matched:
                raise _integrity("切换目标资源身份无法由记录证明")
            pending = [item for item in matched if item.result_code == "intent"]
            if pending:
                item = pending[-1]
                self._control.complete_switch_intent(
                    request_id,
                    item.intent_seq,
                    actual_identity_sha256=target_identity,
                    verified=True,
                )
                return "done"
            # Only recorded failures match the moved target. Record new attempt evidence
            # without rewriting the immutable failed attempt.
            current_step = _step_id(request_id, label, attempt_no)
            if any(item.step_id == current_step for item in prior):
                raise _integrity("切换步骤在当前尝试中已记录失败，不能隐式重试")
            new_intent = self._control.record_switch_intent(
                request_id,
                resource_kind=resource_kind,
                action=action,
                expected_identity_sha256=target_identity,
                step_id=current_step,
            )
            self._control.complete_switch_intent(
                request_id,
                new_intent.intent_seq,
                actual_identity_sha256=target_identity,
                verified=True,
            )
            return "done"
        # source exists, target absent
        source_identity = path_identity(source)
        current_step = _step_id(request_id, label, attempt_no)
        existing_current = [item for item in prior if item.step_id == current_step]
        for item in existing_current:
            if item.expected_identity_sha256 != source_identity:
                raise _integrity("切换步骤身份与已记录内容不一致")
            if item.result_code == "failed":
                raise _integrity("切换步骤在当前尝试中已记录失败，不能隐式重试")
        return "pending"

    def _journal_rename(
        self,
        request_id: str,
        resource_kind: str,
        action: str,
        source: Path,
        target: Path,
        *,
        label: str,
        guard: WorkGuard | None = None,
        attempt_no: int | None = None,
    ) -> None:
        if resource_kind not in {"database", "logos", "organization_logos", "history_objects"}:
            raise _integrity("切换资源类型不合法")
        if action not in {"park_old", "activate_staged", "restore_old", "restore_staged"}:
            raise _integrity("切换动作不合法")
        active = guard or WorkGuard()
        active.check()
        number = self._attempt_no(request_id) if attempt_no is None else attempt_no
        state = self._reconcile_prior_step(
            request_id,
            resource_kind,
            action,
            label,
            source=source,
            target=target,
            attempt_no=number,
            guard=active,
        )
        if state == "done":
            return
        expected_identity = path_identity(source)
        step_id = _step_id(request_id, label, number)
        intent = self._control.record_switch_intent(
            request_id,
            resource_kind=resource_kind,
            action=action,
            expected_identity_sha256=expected_identity,
            step_id=step_id,
        )
        active.check()
        try:
            recovery_storage.rename_durable(source, target)
        except BaseException as exc:
            actual = None
            if not _lexists(source) and _lexists(target):
                try:
                    actual = path_identity(target)
                except SystemRecoveryError:
                    actual = None
            try:
                self._control.complete_switch_intent(
                    request_id,
                    intent.intent_seq,
                    actual_identity_sha256=actual or expected_identity,
                    verified=False,
                )
            except Exception:
                pass
            if isinstance(exc, SystemRecoveryError):
                raise
            raise _storage("恢复资源重命名失败") from exc
        actual_identity = path_identity(target)
        verified = actual_identity == expected_identity
        self._control.complete_switch_intent(
            request_id,
            intent.intent_seq,
            actual_identity_sha256=actual_identity,
            verified=verified,
        )
        if not verified:
            raise _integrity("恢复资源切换身份校验失败")

    def _switch_resources(self, request_id: str, layout: RecoveryLayout, guard: WorkGuard | None = None) -> None:
        active_guard = guard or WorkGuard()
        db_spec = layout.db
        active_db = db_spec.active
        old_db = db_spec.artifact_path("old", request_id)
        stage_db = db_spec.artifact_path("stage", request_id)
        _require_regular(active_db, "当前业务数据库不合法")
        _require_regular(stage_db, "暂存数据库缺失")
        for companion in ("-wal", "-shm", "-journal"):
            if _lexists(db_spec.artifact_path("old", request_id, companion=companion)):
                raise _stale("旧数据库伴随产物已存在")
            if _lexists(db_spec.artifact_path("stage", request_id, companion=companion)):
                raise _integrity("暂存数据库包含不允许的伴随文件")
        if _lexists(old_db):
            raise _stale("旧数据库产物已存在")
        self._journal_rename(
            request_id,
            "database",
            "park_old",
            active_db,
            old_db,
            label="db-main-park",
            guard=active_guard,
        )
        for suffix in ("-wal", "-shm", "-journal"):
            source = Path(str(active_db) + suffix)
            if _lexists(source):
                self._journal_rename(
                    request_id,
                    "database",
                    "park_old",
                    source,
                    db_spec.artifact_path("old", request_id, companion=suffix),
                    label=f"db{suffix[1:]}-park",
                    guard=active_guard,
                )
        self._journal_rename(
            request_id,
            "database",
            "activate_staged",
            stage_db,
            active_db,
            label="db-main-activate",
            guard=active_guard,
        )
        for kind in ("logos", "organization_logos", "history_objects"):
            spec = layout.spec(kind)
            active = spec.active
            old = spec.artifact_path("old", request_id)
            stage = spec.artifact_path("stage", request_id)
            _require_directory(stage, "暂存命名空间目录缺失")
            if _lexists(old):
                raise _stale("旧命名空间产物已存在")
            if _lexists(active):
                _require_directory(active)
                self._journal_rename(
                    request_id,
                    kind,
                    "park_old",
                    active,
                    old,
                    label=f"{kind}-park",
                    guard=active_guard,
                )
            self._journal_rename(
                request_id,
                kind,
                "activate_staged",
                stage,
                active,
                label=f"{kind}-activate",
                guard=active_guard,
            )

    def _active_matches_rollback_states(
        self,
        layout: RecoveryLayout,
        rollback_plan: ActivationPlan | None,
        guard: WorkGuard | None = None,
        *,
        committed_here: bool = False,
    ) -> bool:
        """``committed_here``: this attempt just committed the plan, so only its own changes are checked."""
        if rollback_plan is None:
            return False
        for suffix in (None, "-wal", "-shm", "-journal"):
            if _lexists(layout.db.artifact_path("old", rollback_plan.request_id, companion=suffix)):
                return False
        if not self._rollback_intent_valid(rollback_plan):
            return False
        try:
            if committed_here:
                self._verify_states_match_plan(layout.db.active, rollback_plan, guard)
                return _unrevoked_credentials(layout.db.active, guard) == 0
            artifact = self._control.get_protection_artifact(rollback_plan.request_id)
            if artifact is None:
                return False
            protection_db = layout.db.artifact_path("protection", artifact.protection_id)
            return compare_with_protection(layout.db.active, protection_db, rollback_plan, guard or WorkGuard()).planned
        except SystemRecoveryError:
            if guard is not None:
                # A check that ran out of time proved nothing about the content.
                guard.check()
            return False

    def _rollback_was_interrupted(
        self, request_id: str, layout: RecoveryLayout, previous: _PreviousTrees, plan: ActivationPlan
    ) -> bool:
        """True when an earlier attempt put every database file back and may have started its transaction.

        Runs before the attempt is counted, so missing scratch space or a foreign file costs none.
        """
        if (
            len(self._control.list_attempts(request_id)) >= MAX_ROLLBACK_ATTEMPTS
            or not _lexists(layout.db.active)
            or any(
                _lexists(layout.db.artifact_path("old", request_id, companion=suffix))
                for suffix in (None, "-wal", "-shm", "-journal")
            )
            or not self._rollback_intent_valid(plan)
            or any(
                # The rollback intent is written after all files are back, so a pending activation is stale.
                item.resource_kind == "database" and item.result_code == "intent" and item.action != "activate_staged"
                for item in self._control.list_switch_intents(request_id)
            )
        ):
            return False
        needed = check_interrupted_files(layout.db.active, previous.db_companions, self._guard("preflight"))
        free = directory_free_bytes(sidecar_directory(self._config, "scratch"))
        if free < needed + SCRATCH_MARGIN_BYTES:
            logger.warning("interrupted rollback refused: scratch_space_missing")
            scratch = scratch_device(self._config)
            raise _storage(_space_shortage(scratch, layout.db.device, scratch, free, needed + SCRATCH_MARGIN_BYTES))
        return True

    def _rollback_intent_valid(self, plan: ActivationPlan) -> bool:
        """Only trust a transformed previous DB when its rollback intent proves this plan was written first."""
        try:
            directory = _readonly_sidecar_dir(self._config, "plans")
            path = directory / f"intent-{plan.request_id}-{plan.plan_kind}.json"
            raw = read_private_bytes(path, max_bytes=MAX_PLAN_BYTES)
            value = json.loads(raw.decode("utf-8"))
        except (SystemRecoveryError, UnicodeDecodeError, ValueError):
            return False
        if not isinstance(value, dict) or canonical_bytes(value) != raw:
            return False
        if set(value) != {
            "format",
            "request_id",
            "plan_kind",
            "plan_id",
            "plan_sha256",
            "state_digest",
            "generation",
            "created_at",
        }:
            return False
        return (
            value["format"] == _ACTIVATION_INTENT_FORMAT
            and value["request_id"] == plan.request_id
            and value["plan_kind"] == plan.plan_kind
            and value["plan_id"] == plan.plan_id
            and value["plan_sha256"] == plan.sha256
            and value["state_digest"] == plan.state_digest
            and is_hex_id(value["generation"], 64)
            and isinstance(value["created_at"], str)
            and bool(value["created_at"])
        )

    def _prove_parked_artifact(
        self,
        request_id: str,
        resource_kind: str,
        label: str,
        path: Path,
        attempt_no: int,
        guard: WorkGuard,
    ) -> None:
        guard.check()
        target_identity = path_identity(path)
        intents = self._prior_step_intents(request_id, resource_kind, "park_old", label, attempt_no)
        verified = [item for item in intents if item.result_code == "verified"]
        if verified:
            if any(item.result_code == "intent" for item in intents):
                raise _integrity("存在未解决的切换意图")
            if not all(
                item.expected_identity_sha256 == target_identity and item.actual_identity_sha256 == target_identity
                for item in verified
            ):
                raise _integrity("旧产物身份与切换记录不一致")
            return
        matched = [item for item in intents if item.expected_identity_sha256 == target_identity]
        pending = [item for item in matched if item.result_code == "intent"]
        if pending:
            self._control.complete_switch_intent(
                request_id,
                pending[-1].intent_seq,
                actual_identity_sha256=target_identity,
                verified=True,
            )
            return
        failed = [
            item for item in matched if item.result_code == "failed" and item.actual_identity_sha256 == target_identity
        ]
        if failed:
            current_step = _step_id(request_id, label, attempt_no)
            for item in intents:
                if item.step_id != current_step:
                    continue
                if item.expected_identity_sha256 != target_identity:
                    raise _integrity("切换步骤身份与已记录内容不一致")
                if item.result_code == "failed":
                    raise _integrity("切换步骤在当前尝试中已记录失败，不能隐式重试")
            new_intent = self._control.record_switch_intent(
                request_id,
                resource_kind=resource_kind,
                action="park_old",
                expected_identity_sha256=target_identity,
                step_id=current_step,
            )
            self._control.complete_switch_intent(
                request_id,
                new_intent.intent_seq,
                actual_identity_sha256=target_identity,
                verified=True,
            )
            return
        raise _integrity("旧产物身份无法由切换记录证明")

    def _prove_main_parked(self, request_id: str, old_db: Path, attempt_no: int, guard: WorkGuard) -> None:
        self._prove_parked_artifact(request_id, "database", "db-main-park", old_db, attempt_no, guard)

    def _prove_target_active(self, request_id: str, active_db: Path, attempt_no: int, guard: WorkGuard) -> None:
        guard.check()
        target_identity = path_identity(active_db)
        intents = self._prior_step_intents(request_id, "database", "activate_staged", "db-main-activate", attempt_no)
        verified = [item for item in intents if item.result_code == "verified"]
        if verified:
            if any(item.result_code == "intent" for item in intents):
                raise _integrity("存在未解决的切换意图")
            if not all(
                item.expected_identity_sha256 == target_identity and item.actual_identity_sha256 == target_identity
                for item in verified
            ):
                raise _integrity("当前数据库身份与切换记录不一致")
            return
        matched = [item for item in intents if item.expected_identity_sha256 == target_identity]
        pending = [item for item in matched if item.result_code == "intent"]
        if pending:
            self._control.complete_switch_intent(
                request_id,
                pending[-1].intent_seq,
                actual_identity_sha256=target_identity,
                verified=True,
            )
            return
        failed = [
            item for item in matched if item.result_code == "failed" and item.actual_identity_sha256 == target_identity
        ]
        if failed:
            current_step = _step_id(request_id, "db-main-activate", attempt_no)
            for item in intents:
                if item.step_id != current_step:
                    continue
                if item.expected_identity_sha256 != target_identity:
                    raise _integrity("切换步骤身份与已记录内容不一致")
                if item.result_code == "failed":
                    raise _integrity("切换步骤在当前尝试中已记录失败，不能隐式重试")
            new_intent = self._control.record_switch_intent(
                request_id,
                resource_kind="database",
                action="activate_staged",
                expected_identity_sha256=target_identity,
                step_id=current_step,
            )
            self._control.complete_switch_intent(
                request_id,
                new_intent.intent_seq,
                actual_identity_sha256=target_identity,
                verified=True,
            )
            return
        raise _integrity("当前数据库身份无法由切换记录证明")

    def _main_restore_state(
        self,
        request_id: str,
        layout: RecoveryLayout,
        attempt_no: int,
        guard: WorkGuard,
        rollback_plan: ActivationPlan | None,
    ) -> str:
        active_db = layout.db.active
        old_db = layout.db.artifact_path("old", request_id)
        stage_db = layout.db.artifact_path("stage", request_id)
        target_identity = path_identity(active_db)
        intents = self._prior_step_intents(request_id, "database", "restore_old", "db-main-restore-old", attempt_no)
        if intents:
            latest = intents[-1]
            if latest.result_code == "intent" and any(item.result_code == "verified" for item in intents[:-1]):
                raise _integrity("存在未解决的切换意图")
            if latest.result_code == "verified":
                if any(item.result_code == "intent" for item in intents):
                    raise _integrity("存在未解决的切换意图")
                if (
                    latest.expected_identity_sha256 == target_identity
                    or latest.actual_identity_sha256 == target_identity
                ):
                    return "restored"
                if self._active_matches_rollback_states(layout, rollback_plan, guard):
                    return "restored"
                raise _integrity("旧数据库恢复身份无法由记录证明")
            if latest.result_code in {"intent", "failed"}:
                self._journal_rename(
                    request_id,
                    "database",
                    "restore_old",
                    old_db,
                    active_db,
                    label="db-main-restore-old",
                    guard=guard,
                    attempt_no=attempt_no,
                )
                return "restored"
            raise _integrity("旧数据库恢复记录状态不合法")
        park = self._prior_step_intents(request_id, "database", "park_old", "db-main-park", attempt_no)
        activate = self._prior_step_intents(request_id, "database", "activate_staged", "db-main-activate", attempt_no)
        restored_staged = self._prior_step_intents(
            request_id, "database", "restore_staged", "db-main-restore-staged", attempt_no
        )
        if activate or restored_staged:
            raise _integrity("恢复数据库状态无法由记录证明")
        if park:
            if any(item.result_code in {"verified", "mismatch"} for item in park):
                raise _integrity("恢复数据库前态缺失或身份不明")
            for item in park:
                if item.expected_identity_sha256 != target_identity:
                    raise _integrity("恢复数据库前态身份与切换记录不一致")
                if item.result_code == "intent":
                    self._control.complete_switch_intent(
                        request_id,
                        item.intent_seq,
                        actual_identity_sha256=target_identity,
                        verified=False,
                    )
                elif item.result_code == "failed":
                    if item.actual_identity_sha256 not in {target_identity, item.expected_identity_sha256}:
                        raise _integrity("恢复数据库前态身份与失败记录不一致")
                else:
                    raise _integrity("恢复数据库切换记录状态不合法")
        if not _lexists(stage_db):
            raise _integrity("未切换恢复数据库缺少暂存目标证据")
        _require_regular(stage_db, "暂存数据库缺失")
        _require_regular(active_db, "当前业务数据库不合法")
        return "untouched"

    def _require_staged_companion_source_proof(
        self, request_id: str, suffix: str, active_comp: Path, attempt_no: int, guard: WorkGuard
    ) -> None:
        guard.check()
        identity = path_identity(active_comp)
        label = f"db-{suffix[1:]}-restore-staged"
        intents = self._prior_step_intents(request_id, "database", "restore_staged", label, attempt_no)
        if not intents:
            raise _integrity("回滚数据库伴随移动缺少既有记录证明")
        for item in intents:
            if item.result_code == "verified":
                raise _integrity("回滚数据库伴随移动记录与当前状态冲突")
            if item.expected_identity_sha256 != identity:
                raise _integrity("回滚数据库伴随身份与既有移动记录不一致")
            if item.result_code == "failed" and item.actual_identity_sha256 not in {None, identity}:
                raise _integrity("回滚数据库伴随移动失败身份不一致")

    def _require_staged_companion_target_proof(
        self, request_id: str, suffix: str, stage_comp: Path, attempt_no: int, guard: WorkGuard
    ) -> None:
        guard.check()
        identity = path_identity(stage_comp)
        label = f"db-{suffix[1:]}-restore-staged"
        intents = self._prior_step_intents(request_id, "database", "restore_staged", label, attempt_no)
        if not intents:
            raise _integrity("回滚数据库伴随移动缺少既有记录证明")
        for item in intents:
            if item.expected_identity_sha256 != identity:
                raise _integrity("回滚数据库伴随身份与既有移动记录不一致")
            if item.result_code != "intent" and item.actual_identity_sha256 != identity:
                raise _integrity("回滚数据库伴随移动结果身份不一致")

    def _precheck_rollback_companion_provenance(
        self,
        request_id: str,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        attempt_no: int,
        guard: WorkGuard,
        *,
        old_exists: bool,
        active_exists: bool,
    ) -> None:
        if old_exists and active_exists:
            self._precheck_pre_restore_companions(request_id, layout, previous, attempt_no, guard)
        elif old_exists:
            self._precheck_partial_restore_companions(request_id, layout, previous, attempt_no, guard)
        elif active_exists and self._prior_step_intents(
            request_id, "database", "restore_old", "db-main-restore-old", attempt_no
        ):
            self._precheck_restored_companions(request_id, layout, previous, attempt_no, guard)

    def _precheck_pre_restore_companions(
        self,
        request_id: str,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        attempt_no: int,
        guard: WorkGuard,
    ) -> None:
        for suffix in ("-wal", "-shm", "-journal"):
            active_comp = Path(str(layout.db.active) + suffix)
            old_comp = layout.db.artifact_path("old", request_id, companion=suffix)
            stage_comp = layout.db.artifact_path("stage", request_id, companion=suffix)
            has_active = _lexists(active_comp)
            has_old = _lexists(old_comp)
            has_stage = _lexists(stage_comp)
            if has_active and has_stage:
                continue
            if has_old and suffix not in previous.db_companions:
                continue
            missing_previous = suffix in previous.db_companions and not has_old
            if has_active and not missing_previous:
                self._require_staged_companion_source_proof(request_id, suffix, active_comp, attempt_no, guard)
            elif not has_active and has_stage and not missing_previous:
                self._require_staged_companion_target_proof(request_id, suffix, stage_comp, attempt_no, guard)

    def _precheck_partial_restore_companions(
        self,
        request_id: str,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        attempt_no: int,
        guard: WorkGuard,
    ) -> None:
        swapped_target = bool(
            self._prior_step_intents(request_id, "database", "restore_staged", "db-main-restore-staged", attempt_no)
        )
        for suffix in ("-wal", "-shm", "-journal"):
            active_comp = Path(str(layout.db.active) + suffix)
            old_comp = layout.db.artifact_path("old", request_id, companion=suffix)
            stage_comp = layout.db.artifact_path("stage", request_id, companion=suffix)
            has_active = _lexists(active_comp)
            has_old = _lexists(old_comp)
            has_stage = _lexists(stage_comp)
            if has_active:
                if has_stage or (has_old and suffix not in previous.db_companions):
                    continue
                if suffix in previous.db_companions and not has_old:
                    continue
                if swapped_target:
                    self._require_staged_companion_source_proof(request_id, suffix, active_comp, attempt_no, guard)
            elif has_stage:
                if has_old and suffix not in previous.db_companions:
                    continue
                if suffix in previous.db_companions and not has_old:
                    continue
                self._require_staged_companion_target_proof(request_id, suffix, stage_comp, attempt_no, guard)

    def _precheck_restored_companions(
        self,
        request_id: str,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        attempt_no: int,
        guard: WorkGuard,
    ) -> None:
        for suffix in ("-wal", "-shm", "-journal"):
            active_comp = Path(str(layout.db.active) + suffix)
            old_comp = layout.db.artifact_path("old", request_id, companion=suffix)
            stage_comp = layout.db.artifact_path("stage", request_id, companion=suffix)
            has_active = _lexists(active_comp)
            has_old = _lexists(old_comp)
            has_stage = _lexists(stage_comp)
            if has_old and suffix not in previous.db_companions:
                continue
            if has_active:
                if has_old or has_stage or suffix in previous.db_companions:
                    continue
                self._require_staged_companion_source_proof(request_id, suffix, active_comp, attempt_no, guard)
            elif has_stage and suffix not in previous.db_companions:
                self._require_staged_companion_target_proof(request_id, suffix, stage_comp, attempt_no, guard)

    def _restore_previous_resources(
        self,
        request_id: str,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        guard: WorkGuard | None = None,
        rollback_plan: ActivationPlan | None = None,
        attempt_no: int | None = None,
    ) -> None:
        active_guard = guard or WorkGuard()
        number = self._attempt_no(request_id) if attempt_no is None else attempt_no
        if type(number) is not int or number < 0:
            raise _invalid("回滚尝试编号不合法")
        active_guard.check()
        db_spec = layout.db
        active_db = db_spec.active
        old_db = db_spec.artifact_path("old", request_id)
        stage_db = db_spec.artifact_path("stage", request_id)
        suffixes = ("-wal", "-shm", "-journal")

        def companion_path(slot: str, suffix: str) -> Path:
            return db_spec.artifact_path(slot, request_id, companion=suffix)

        old_exists = _lexists(old_db)
        active_exists = _lexists(active_db)
        stage_exists = _lexists(stage_db)
        if old_exists:
            _require_regular(old_db, "旧数据库产物不合法")
        if active_exists:
            _require_regular(active_db, "当前业务数据库不合法")
        if stage_exists:
            _require_regular(stage_db, "暂存数据库产物不合法")
        for suffix in suffixes:
            for path in (Path(str(active_db) + suffix), companion_path("old", suffix), companion_path("stage", suffix)):
                if _lexists(path):
                    _require_regular(path, "数据库伴随文件不合法")
        if not old_exists and not active_exists:
            raise _integrity("回滚数据库前态缺失")
        if old_exists and active_exists and stage_exists:
            raise _integrity("回滚数据库路径状态存在歧义")

        self._precheck_rollback_companion_provenance(
            request_id,
            layout,
            previous,
            number,
            active_guard,
            old_exists=old_exists,
            active_exists=active_exists,
        )

        if old_exists:
            self._prove_main_parked(request_id, old_db, number, active_guard)
            if active_exists:
                self._prove_target_active(request_id, active_db, number, active_guard)
                for suffix in suffixes:
                    active_comp = Path(str(active_db) + suffix)
                    old_comp = companion_path("old", suffix)
                    stage_comp = companion_path("stage", suffix)
                    has_active = _lexists(active_comp)
                    has_old = _lexists(old_comp)
                    has_stage = _lexists(stage_comp)
                    if has_active and has_stage:
                        raise _integrity("回滚数据库伴随路径状态存在歧义")
                    if has_old and suffix not in previous.db_companions:
                        raise _integrity("回滚数据库伴随证据未记录")
                    if has_old:
                        self._prove_parked_artifact(
                            request_id,
                            "database",
                            f"db{suffix[1:]}-park",
                            old_comp,
                            number,
                            active_guard,
                        )
                    if has_active:
                        if suffix in previous.db_companions and not has_old:
                            raise _integrity("回滚数据库伴随前态缺失")
                    elif has_old:
                        pass
                    elif suffix in previous.db_companions:
                        raise _integrity("回滚数据库伴随前态缺失")
                self._journal_rename(
                    request_id,
                    "database",
                    "restore_staged",
                    active_db,
                    stage_db,
                    label="db-main-restore-staged",
                    guard=active_guard,
                    attempt_no=number,
                )
                for suffix in suffixes:
                    active_comp = Path(str(active_db) + suffix)
                    stage_comp = companion_path("stage", suffix)
                    if _lexists(active_comp):
                        if _lexists(stage_comp):
                            raise _integrity("回滚数据库伴随路径状态存在歧义")
                        self._journal_rename(
                            request_id,
                            "database",
                            "restore_staged",
                            active_comp,
                            stage_comp,
                            label=f"db-{suffix[1:]}-restore-staged",
                            guard=active_guard,
                            attempt_no=number,
                        )
                    elif _lexists(stage_comp):
                        self._journal_rename(
                            request_id,
                            "database",
                            "restore_staged",
                            active_comp,
                            stage_comp,
                            label=f"db-{suffix[1:]}-restore-staged",
                            guard=active_guard,
                            attempt_no=number,
                        )
                self._journal_rename(
                    request_id,
                    "database",
                    "restore_old",
                    old_db,
                    active_db,
                    label="db-main-restore-old",
                    guard=active_guard,
                    attempt_no=number,
                )
                for suffix in suffixes:
                    old_comp = companion_path("old", suffix)
                    active_comp = Path(str(active_db) + suffix)
                    if _lexists(old_comp):
                        if _lexists(active_comp):
                            raise _integrity("回滚数据库伴随路径状态存在歧义")
                        self._journal_rename(
                            request_id,
                            "database",
                            "restore_old",
                            old_comp,
                            active_comp,
                            label=f"db-{suffix[1:]}-restore-old",
                            guard=active_guard,
                            attempt_no=number,
                        )
                    elif suffix in previous.db_companions:
                        if not _lexists(active_comp):
                            raise _integrity("回滚数据库伴随前态缺失")
                self._restore_previous_namespaces(request_id, layout, previous, active_guard, number)
                return

            swapped_target = bool(
                self._prior_step_intents(request_id, "database", "restore_staged", "db-main-restore-staged", number)
            )
            if swapped_target:
                self._journal_rename(
                    request_id,
                    "database",
                    "restore_staged",
                    active_db,
                    stage_db,
                    label="db-main-restore-staged",
                    guard=active_guard,
                    attempt_no=number,
                )
            untouched_old: set[str] = set()
            for suffix in suffixes:
                active_comp = Path(str(active_db) + suffix)
                old_comp = companion_path("old", suffix)
                stage_comp = companion_path("stage", suffix)
                has_active = _lexists(active_comp)
                has_old = _lexists(old_comp)
                has_stage = _lexists(stage_comp)
                if has_active and has_stage:
                    raise _integrity("回滚数据库伴随路径状态存在歧义")
                if has_active and has_old and not swapped_target:
                    raise _integrity("回滚数据库伴随路径状态存在歧义")
                if has_old and suffix not in previous.db_companions:
                    raise _integrity("回滚数据库伴随证据未记录")
                if has_old:
                    self._prove_parked_artifact(
                        request_id,
                        "database",
                        f"db{suffix[1:]}-park",
                        old_comp,
                        number,
                        active_guard,
                    )
                if has_active:
                    if suffix in previous.db_companions and not has_old:
                        park_intents = self._prior_step_intents(
                            request_id, "database", "park_old", f"db{suffix[1:]}-park", number
                        )
                        if any(item.result_code in {"verified", "mismatch"} for item in park_intents):
                            raise _integrity("回滚数据库伴随身份无法由记录证明")
                        active_identity = path_identity(active_comp)
                        if any(
                            item.result_code == "failed" and item.expected_identity_sha256 != active_identity
                            for item in park_intents
                        ):
                            raise _integrity("回滚数据库伴随身份与切换记录不一致")
                        for item in park_intents:
                            if item.result_code == "intent":
                                if item.expected_identity_sha256 != active_identity:
                                    raise _integrity("回滚数据库伴随身份与切换记录不一致")
                                self._control.complete_switch_intent(
                                    request_id,
                                    item.intent_seq,
                                    actual_identity_sha256=active_identity,
                                    verified=False,
                                )
                        if self._hash_companion(active_comp, active_guard) != previous.db_companions[suffix]:
                            raise _integrity("回滚数据库伴随文件前态不一致")
                        untouched_old.add(suffix)
                    elif suffix not in previous.db_companions and not swapped_target:
                        raise _integrity("回滚数据库伴随状态存在未知产物")
                    elif suffix in previous.db_companions and has_old and not swapped_target:
                        raise _integrity("回滚数据库伴随路径状态存在歧义")
                elif has_stage:
                    if suffix in previous.db_companions and not has_old:
                        raise _integrity("回滚数据库伴随前态缺失")
                elif has_old:
                    pass
                elif suffix in previous.db_companions:
                    raise _integrity("回滚数据库伴随前态缺失")
            for suffix in suffixes:
                active_comp = Path(str(active_db) + suffix)
                stage_comp = companion_path("stage", suffix)
                if suffix in untouched_old:
                    continue
                if _lexists(active_comp):
                    if suffix not in previous.db_companions and not swapped_target:
                        raise _integrity("回滚数据库伴随状态存在未知产物")
                    self._journal_rename(
                        request_id,
                        "database",
                        "restore_staged",
                        active_comp,
                        stage_comp,
                        label=f"db-{suffix[1:]}-restore-staged",
                        guard=active_guard,
                        attempt_no=number,
                    )
                elif _lexists(stage_comp):
                    self._journal_rename(
                        request_id,
                        "database",
                        "restore_staged",
                        active_comp,
                        stage_comp,
                        label=f"db-{suffix[1:]}-restore-staged",
                        guard=active_guard,
                        attempt_no=number,
                    )
            self._journal_rename(
                request_id,
                "database",
                "restore_old",
                old_db,
                active_db,
                label="db-main-restore-old",
                guard=active_guard,
                attempt_no=number,
            )
            for suffix in suffixes:
                old_comp = companion_path("old", suffix)
                active_comp = Path(str(active_db) + suffix)
                if _lexists(old_comp):
                    if _lexists(active_comp):
                        raise _integrity("回滚数据库伴随路径状态存在歧义")
                    self._journal_rename(
                        request_id,
                        "database",
                        "restore_old",
                        old_comp,
                        active_comp,
                        label=f"db-{suffix[1:]}-restore-old",
                        guard=active_guard,
                        attempt_no=number,
                    )
                elif suffix in previous.db_companions and suffix not in untouched_old:
                    if not _lexists(active_comp):
                        raise _integrity("回滚数据库伴随前态缺失")
            self._restore_previous_namespaces(request_id, layout, previous, active_guard, number)
            return

        state = self._main_restore_state(request_id, layout, number, active_guard, rollback_plan)
        if state == "untouched":
            changed = False
            problem: str | None = None
            for suffix in suffixes:
                active_comp = Path(str(active_db) + suffix)
                old_comp = companion_path("old", suffix)
                stage_comp = companion_path("stage", suffix)
                if _lexists(old_comp) or _lexists(stage_comp):
                    raise _integrity("回滚数据库伴随状态存在未记录产物")
                active_exists = _lexists(active_comp)
                if suffix in previous.db_companions:
                    if not active_exists:
                        changed = True
                        problem = problem or "回滚数据库伴随前态缺失"
                    elif self._hash_companion(active_comp, active_guard) != previous.db_companions[suffix]:
                        changed = True
                        problem = problem or "回滚数据库伴随文件前态不一致"
                elif active_exists:
                    changed = True
                    problem = problem or "回滚数据库伴随状态存在未知产物"
            if changed and not self._active_matches_rollback_states(layout, rollback_plan, active_guard):
                raise _integrity(problem or "回滚数据库伴随状态无法由已验证转换证明")
            self._restore_previous_namespaces(request_id, layout, previous, active_guard, number)
            return
        for suffix in suffixes:
            active_comp = Path(str(active_db) + suffix)
            old_comp = companion_path("old", suffix)
            stage_comp = companion_path("stage", suffix)
            has_active = _lexists(active_comp)
            has_old = _lexists(old_comp)
            has_stage = _lexists(stage_comp)
            if has_active and (has_old or has_stage):
                raise _integrity("回滚数据库伴随路径状态存在歧义")
            if has_old and suffix not in previous.db_companions:
                raise _integrity("回滚数据库伴随证据未记录")
            if has_old:
                self._prove_parked_artifact(
                    request_id,
                    "database",
                    f"db{suffix[1:]}-park",
                    old_comp,
                    number,
                    active_guard,
                )
                self._journal_rename(
                    request_id,
                    "database",
                    "restore_old",
                    old_comp,
                    active_comp,
                    label=f"db-{suffix[1:]}-restore-old",
                    guard=active_guard,
                    attempt_no=number,
                )
                continue
            if suffix in previous.db_companions:
                intents = self._prior_step_intents(
                    request_id, "database", "restore_old", f"db-{suffix[1:]}-restore-old", number
                )
                if has_active:
                    if not intents:
                        raise _integrity("回滚后的数据库伴随身份无法证明")
                    latest = intents[-1]
                    if latest.result_code == "intent" and any(item.result_code == "verified" for item in intents[:-1]):
                        raise _integrity("存在未解决的切换意图")
                    target_identity = path_identity(active_comp)
                    if latest.result_code == "verified":
                        if any(item.result_code == "intent" for item in intents):
                            raise _integrity("存在未解决的切换意图")
                        if (
                            latest.expected_identity_sha256 == target_identity
                            or latest.actual_identity_sha256 == target_identity
                            or self._active_matches_rollback_states(layout, rollback_plan, active_guard)
                        ):
                            continue
                        raise _integrity("回滚后的数据库伴随身份无法证明")
                    if latest.result_code in {"intent", "failed"}:
                        self._journal_rename(
                            request_id,
                            "database",
                            "restore_old",
                            old_comp,
                            active_comp,
                            label=f"db-{suffix[1:]}-restore-old",
                            guard=active_guard,
                            attempt_no=number,
                        )
                        continue
                    raise _integrity("回滚数据库伴随记录状态不合法")
                verified = [item for item in intents if item.result_code == "verified"]
                if (
                    not verified
                    or any(item.result_code == "intent" for item in intents)
                    or not self._active_matches_rollback_states(layout, rollback_plan, active_guard)
                ):
                    raise _integrity("回滚后的数据库伴随文件缺失")
            else:
                if has_stage:
                    self._journal_rename(
                        request_id,
                        "database",
                        "restore_staged",
                        active_comp,
                        stage_comp,
                        label=f"db-{suffix[1:]}-restore-staged",
                        guard=active_guard,
                        attempt_no=number,
                    )
                elif has_active:
                    self._journal_rename(
                        request_id,
                        "database",
                        "restore_staged",
                        active_comp,
                        stage_comp,
                        label=f"db-{suffix[1:]}-restore-staged",
                        guard=active_guard,
                        attempt_no=number,
                    )
        self._restore_previous_namespaces(request_id, layout, previous, active_guard, number)

    def _restore_previous_namespaces(
        self,
        request_id: str,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        guard: WorkGuard,
        attempt_no: int,
    ) -> None:
        for kind in ("logos", "organization_logos", "history_objects"):
            guard.check()
            spec = layout.spec(kind)
            active = spec.active
            old = spec.artifact_path("old", request_id)
            stage = spec.artifact_path("stage", request_id)
            old_exists = _lexists(old)
            active_exists = _lexists(active)
            stage_exists = _lexists(stage)
            if old_exists:
                _require_directory(old, "旧命名空间产物不合法")
                if active_exists:
                    _require_directory(active, "当前命名空间不合法")
                    if stage_exists:
                        raise _integrity("回滚命名空间路径状态存在歧义")
                    self._journal_rename(
                        request_id,
                        kind,
                        "restore_staged",
                        active,
                        stage,
                        label=f"{kind}-restore-staged",
                        guard=guard,
                        attempt_no=attempt_no,
                    )
                self._journal_rename(
                    request_id,
                    kind,
                    "restore_old",
                    old,
                    active,
                    label=f"{kind}-restore-old",
                    guard=guard,
                    attempt_no=attempt_no,
                )
            else:
                snap = previous.dirs[kind]
                if snap.present:
                    if not active_exists:
                        raise _integrity("回滚命名空间前态缺失")
                    _require_directory(active, "当前命名空间不合法")
                else:
                    if active_exists:
                        if stage_exists:
                            raise _integrity("回滚命名空间路径状态存在歧义")
                        _require_directory(active, "当前命名空间不合法")
                        self._journal_rename(
                            request_id,
                            kind,
                            "restore_staged",
                            active,
                            stage,
                            label=f"{kind}-restore-staged",
                            guard=guard,
                            attempt_no=attempt_no,
                        )

    # --- receipts / intents ----------------------------------------------

    def _write_activation_intent(
        self,
        request_id: str,
        plan: ActivationPlan,
        record: Any,
        generation: str,
        *,
        guard: WorkGuard | None = None,
    ) -> None:
        active = guard or WorkGuard()
        active.check()
        directory = sidecar_directory(self._config, "plans")
        path = directory / f"intent-{request_id}-{plan.plan_kind}.json"
        payload = canonical_bytes(
            {
                "format": _ACTIVATION_INTENT_FORMAT,
                "request_id": request_id,
                "plan_kind": plan.plan_kind,
                "plan_id": plan.plan_id,
                "plan_sha256": plan.sha256,
                "state_digest": plan.state_digest,
                "generation": generation,
                "created_at": _timestamp(),
            }
        )
        if _lexists(path):
            existing = read_private_bytes(path, max_bytes=MAX_PLAN_BYTES)
            try:
                value = json.loads(existing.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise _integrity("激活意图边车损坏") from exc
            if (
                not isinstance(value, dict)
                or value.get("request_id") != request_id
                or value.get("plan_kind") != plan.plan_kind
                or value.get("plan_id") != plan.plan_id
                or value.get("plan_sha256") != record.plan_sha256
                or value.get("state_digest") != plan.state_digest
                or value.get("generation") != generation
            ):
                raise _integrity("激活意图边车不一致")
            return
        write_immutable_file(path, payload, scratch=sidecar_directory(self._config, "scratch"))

    def _switch_plan_document(
        self,
        request_id: str,
        previous: _PreviousTrees,
        generation: str,
    ) -> dict[str, Any]:
        return {
            "format": _SWITCH_PLAN_FORMAT,
            "request_id": request_id,
            "generation": generation,
            "namespaces": {
                kind: {
                    "present": snap.present,
                    "digest": snap.digest,
                }
                for kind, snap in sorted(previous.dirs.items())
            },
            "db_companions": dict(sorted(previous.db_companions.items())),
            "created_at": _timestamp(),
        }

    def _write_switch_plan(
        self,
        request_id: str,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        generation: str,
    ) -> None:
        directory = sidecar_directory(self._config, "plans")
        path = directory / f"switch-{request_id}.json"
        document = self._switch_plan_document(request_id, previous, generation)
        payload = canonical_bytes(document)
        if _lexists(path):
            existing = read_private_bytes(path, max_bytes=MAX_PLAN_BYTES)
            try:
                value = json.loads(existing.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise _integrity("切换前态清单损坏") from exc
            expected = dict(document)
            expected.pop("created_at")
            if not isinstance(value, dict) or canonical_bytes(value) != existing:
                raise _integrity("切换前态清单不是规范编码")
            actual = dict(value)
            actual.pop("created_at", None)
            if actual != expected:
                raise _integrity("切换前态清单与当前前态不一致")
            return
        write_immutable_file(path, payload, scratch=sidecar_directory(self._config, "scratch"))

    def _receipt_document(
        self,
        request_id: str,
        *,
        outcome: str,
        direction: str,
        protection: ProtectionDescriptor | None,
        binding_digest: str | None,
        plan_sha256: str | None,
        state_digest: str | None,
        generation: str | None,
        control_phase: str,
        rollback_attempt: int | None,
        authority: str,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        return {
            "format": _RECEIPT_FORMAT,
            "outcome": outcome,
            "direction": direction,
            "request_id": request_id,
            "protection_id": protection.protection_id if protection is not None else None,
            "manifest_sha256": protection.manifest_sha256 if protection is not None else None,
            "binding_digest": binding_digest,
            "plan_sha256": plan_sha256,
            "state_digest": state_digest,
            "generation": generation,
            "control_phase": control_phase,
            "rollback_attempt": rollback_attempt,
            "authority": authority,
            "created_at": created_at if created_at is not None else _timestamp(),
        }

    def _receipt_path(self, request_id: str, outcome: str, *, create: bool = True) -> Path:
        directory = (
            sidecar_directory(self._config, "receipts") if create else _readonly_sidecar_dir(self._config, "receipts")
        )
        filename = (
            f"{request_id}-aborted.json" if outcome == "aborted_before_switch" else f"{request_id}-{outcome}.json"
        )
        return directory / filename

    def _write_receipt(
        self,
        request_id: str,
        *,
        outcome: str,
        direction: str,
        protection: ProtectionDescriptor | None,
        binding_digest: str | None,
        plan_sha256: str | None,
        state_digest: str | None,
        generation: str | None,
        control_phase: str,
        rollback_attempt: int | None = None,
        authority: str = "tentative",
    ) -> tuple[Path, str]:
        document = self._receipt_document(
            request_id,
            outcome=outcome,
            direction=direction,
            protection=protection,
            binding_digest=binding_digest,
            plan_sha256=plan_sha256,
            state_digest=state_digest,
            generation=generation,
            control_phase=control_phase,
            rollback_attempt=rollback_attempt,
            authority=authority,
        )
        payload = canonical_bytes(document)
        if len(payload) > MAX_RECEIPT_BYTES:
            raise _integrity("恢复回执超出大小上限")
        path = self._receipt_path(request_id, outcome)
        write_atomic_file(path, payload)
        return path, _sha(payload)

    def _mark_receipt_authoritative(
        self,
        request_id: str,
        *,
        outcome: str,
        direction: str,
        protection: ProtectionDescriptor | None,
        binding_digest: str | None,
        plan_sha256: str | None,
        state_digest: str | None,
        generation: str | None,
        control_phase: str,
        rollback_attempt: int | None = None,
        created_at: str | None = None,
    ) -> str:
        path = self._receipt_path(request_id, outcome)
        preserved_created_at = created_at
        if preserved_created_at is None and _lexists(path):
            try:
                existing_raw = read_private_bytes(path, max_bytes=MAX_RECEIPT_BYTES)
                existing = json.loads(existing_raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, SystemRecoveryError):
                existing = None
            if (
                isinstance(existing, dict)
                and set(existing) == _RECEIPT_FIELDS
                and canonical_bytes(existing) == existing_raw
                and existing.get("authority") == "tentative"
            ):
                expected_pre = _RECEIPT_PREDECESSOR.get(outcome)
                if expected_pre is not None:
                    phase_matches = existing.get("control_phase") == expected_pre
                else:
                    phase_value = existing.get("control_phase")
                    phase_matches = isinstance(phase_value, str) and 1 <= len(phase_value) <= 64
                expected_fields = {
                    "format": _RECEIPT_FORMAT,
                    "outcome": outcome,
                    "direction": direction,
                    "request_id": request_id,
                    "protection_id": protection.protection_id if protection is not None else None,
                    "manifest_sha256": protection.manifest_sha256 if protection is not None else None,
                    "binding_digest": binding_digest,
                    "plan_sha256": plan_sha256,
                    "state_digest": state_digest,
                    "generation": generation,
                    "rollback_attempt": rollback_attempt,
                }
                candidate = existing.get("created_at")
                if (
                    phase_matches
                    and all(existing.get(key) == value for key, value in expected_fields.items())
                    and type(candidate) is str
                    and 1 <= len(candidate) <= 64
                ):
                    preserved_created_at = candidate
        if preserved_created_at is not None:
            if type(preserved_created_at) is not str or not 1 <= len(preserved_created_at) <= 64:
                raise _integrity("恢复回执时间字段不合法")
        document = self._receipt_document(
            request_id,
            outcome=outcome,
            direction=direction,
            protection=protection,
            binding_digest=binding_digest,
            plan_sha256=plan_sha256,
            state_digest=state_digest,
            generation=generation,
            control_phase=control_phase,
            rollback_attempt=rollback_attempt,
            authority="authoritative",
            created_at=preserved_created_at,
        )
        payload = canonical_bytes(document)
        if len(payload) > MAX_RECEIPT_BYTES:
            raise _integrity("恢复回执超出大小上限")
        write_atomic_file(path, payload)
        return _sha(payload)

    def _validate_terminal_receipt_fields(self, document: Any, request_id: str, phase: str) -> tuple[str, str]:
        if not isinstance(document, dict) or set(document) != _RECEIPT_FIELDS:
            raise _integrity("恢复回执字段不合法")
        expected_outcome, expected_direction = _RECEIPT_OUTCOME_DIRECTION[phase]
        if document.get("format") != _RECEIPT_FORMAT:
            raise _integrity("恢复回执格式不受支持")
        if document.get("outcome") != expected_outcome or document.get("direction") != expected_direction:
            raise _integrity("恢复回执结果或方向与终态不一致")
        if document.get("request_id") != request_id or not is_hex_id(request_id, 32):
            raise _integrity("恢复回执请求标识不一致")
        if type(document.get("protection_id")) is not str or not is_hex_id(document["protection_id"], 32):
            raise _integrity("恢复回执保护集标识不合法")
        for key in ("manifest_sha256", "binding_digest", "plan_sha256", "state_digest", "generation"):
            if type(document.get(key)) is not str or not is_hex_id(document[key], 64):
                raise _integrity("恢复回执摘要字段不合法")
        rollback_attempt = document.get("rollback_attempt")
        if phase == "completed" and rollback_attempt is not None:
            raise _integrity("恢复回执回滚尝试字段不合法")
        if phase == "rolled_back" and (
            type(rollback_attempt) is not int or not 1 <= rollback_attempt <= MAX_ROLLBACK_ATTEMPTS
        ):
            raise _integrity("恢复回执回滚尝试字段不合法")
        authority = document.get("authority")
        control_phase = document.get("control_phase")
        if type(authority) is not str or authority not in {"tentative", "authoritative"}:
            raise _integrity("恢复回执权威标记不合法")
        if type(control_phase) is not str or not 1 <= len(control_phase) <= 64:
            raise _integrity("恢复回执控制阶段不合法")
        if authority == "authoritative":
            if control_phase != phase:
                raise _integrity("恢复回执权威阶段与终态不一致")
        elif control_phase != _RECEIPT_PREDECESSOR[phase]:
            raise _integrity("暂定恢复回执阶段与终态前驱不一致")
        created_at = document.get("created_at")
        if type(created_at) is not str or not 1 <= len(created_at) <= 64:
            raise _integrity("恢复回执时间字段不合法")
        return expected_outcome, expected_direction

    def _validated_terminal_receipt(
        self, request_id: str, view: Any, *, guard: WorkGuard | None = None
    ) -> tuple[dict[str, Any], str]:
        """Independently validate a terminal/tentative receipt using only read-only authority."""
        phase = view.phase
        if phase not in _RECEIPT_OUTCOME_DIRECTION:
            raise _integrity("恢复请求未进入可校验终态")
        if view.request_id != request_id:
            raise _integrity("恢复请求视图不一致")
        if guard is not None:
            guard.check()
        outcome = _RECEIPT_OUTCOME_DIRECTION[phase][0]
        directory = _readonly_sidecar_dir(self._config, "receipts")
        path = directory / f"{request_id}-{outcome}.json"
        if not _lexists(path):
            raise _integrity("恢复终态缺少回执")
        raw = read_private_bytes(path, max_bytes=MAX_RECEIPT_BYTES)
        try:
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise _integrity("恢复回执不是合法 JSON") from exc
        if not isinstance(document, dict) or canonical_bytes(document) != raw:
            raise _integrity("恢复回执不是规范编码")
        self._validate_terminal_receipt_fields(document, request_id, phase)

        try:
            probe = probe_control(self._config)
        except SystemRecoveryError as exc:
            raise _integrity("恢复安装锚点不可确认") from exc
        if (
            not probe.present
            or probe.install is None
            or probe.install.state != "initialized"
            or probe.generation is None
        ):
            raise _integrity("恢复安装锚点不可确认")
        if probe.generation.prepared_generation is not None:
            raise _integrity("恢复终态存在未解决代际准备记录")
        trusted = current_trusted_snapshot(self._config, guard)
        if (
            trusted.installation_id != probe.install.installation_id
            or trusted.control_id != probe.install.control_id
            or trusted.counter != probe.generation.active_counter
            or trusted.generation != probe.generation.active_generation
        ):
            raise _integrity("恢复终态安装锚点不一致")

        try:
            protection_id, manifest_sha, manifest, _manifest_snapshot = read_request_protection_metadata(
                self._config, request_id, guard=guard
            )
        except Exception as exc:
            raise _integrity("恢复终态保护集证据不可确认") from exc
        if manifest.get("request_id") != request_id:
            raise _integrity("恢复保护集与请求不匹配")
        prov = manifest["provenance"]
        if prov["configured_installation_id"] != configured_installation_id(self._config):
            raise _integrity("恢复保护集不属于当前安装")
        if prov["installation_id"] != trusted.installation_id or prov["control_id"] != trusted.control_id:
            raise _integrity("恢复保护集安装身份与当前锚点不一致")
        if type(view.generation) is not str or not is_hex_id(view.generation, 64):
            raise _integrity("恢复请求代际不合法")
        if prov["generation"] != view.generation:
            raise _integrity("恢复保护集代际与请求不一致")
        fence = self._control.get_request_fence(request_id)
        if fence is None:
            raise _integrity("恢复终态缺少请求绑定代际证据")
        if (
            fence.request_id != request_id
            or fence.installation_id != trusted.installation_id
            or fence.installation_id != prov["installation_id"]
            or fence.control_id != trusted.control_id
            or fence.control_id != prov["control_id"]
        ):
            raise _integrity("恢复请求绑定代际证据与锚点不一致")
        if (
            fence.pre_counter != prov["counter"]
            or fence.pre_generation != prov["generation"]
            or fence.pre_generation != view.generation
        ):
            raise _integrity("恢复请求绑定代际证据与保护集不一致")
        if fence.post_counter != fence.pre_counter + 1 or fence.post_generation == fence.pre_generation:
            raise _integrity("恢复请求绑定代际证据不合法")
        if trusted.counter < fence.post_counter:
            raise _integrity("恢复终态代际不能由当前锚点独立证明")
        if trusted.counter == fence.post_counter and trusted.generation != fence.post_generation:
            raise _integrity("恢复终态代际与当前锚点不一致")
        expected_binding = activation_binding_digest(
            request_id=request_id,
            target_kind=view.target_kind,
            target_id=view.target_id,
            expected_manifest_sha256=view.expected_manifest_sha256,
            compatibility_digest=view.compatibility_digest,
            contract_digest=view.contract_digest,
            installation_id=trusted.installation_id,
            control_id=trusted.control_id,
            generation=prov["generation"],
            counter=prov["counter"],
            protection_id=protection_id,
            protection_manifest_sha256=manifest_sha,
        )
        pair = self._load_plan_pair(request_id, expected_binding=expected_binding, cache=False)
        if pair.binding_digest != expected_binding:
            raise _integrity("恢复激活计划绑定与授权记录不一致")
        plan = pair.target if phase == "completed" else pair.rollback
        record = pair.target_record if phase == "completed" else pair.rollback_record
        if (
            document["protection_id"] != protection_id
            or document["manifest_sha256"] != manifest_sha
            or document["binding_digest"] != expected_binding
            or document["plan_sha256"] != record.plan_sha256
            or document["state_digest"] != plan.state_digest
            or document["generation"] != fence.post_generation
        ):
            raise _integrity("恢复回执与独立授权记录不一致")

        page = self._control.list_retained_pairs(limit=MAX_STORED_PAIRS)
        if page.total > MAX_STORED_PAIRS or page.total != len(page.items):
            raise _integrity("保留恢复代际记录不完整")
        if page.total == MAX_STORED_PAIRS:
            for item in page.items:
                try:
                    item_phase = self._control.get_request(item.request_id).phase
                except SystemRecoveryError as exc:
                    if exc.code != SYSTEM_RECOVERY_NOT_FOUND:
                        raise
                    raise _integrity("保留恢复代际记录不完整") from exc
                if item_phase not in {"completed", "rolled_back", "aborted_before_switch"}:
                    raise _integrity("保留恢复代际记录不完整")
        active_pairs = [item for item in page.items if item.state == "active" and item.request_id == request_id]
        if len(active_pairs) != 1:
            raise _integrity("保留恢复代际活动记录不唯一")
        retained = active_pairs[0]
        if retained.protection_id != protection_id or retained.old_generation_id != fence.pre_generation[:32]:
            raise _integrity("保留恢复代际记录与终态不一致")

        attempts = self._control.list_attempts(request_id)
        numbers = [attempt.attempt_no for attempt in attempts]
        if any(attempt.request_id != request_id for attempt in attempts):
            raise _integrity("回滚尝试归属不一致")
        if numbers != list(range(1, len(attempts) + 1)) or len(attempts) > MAX_ROLLBACK_ATTEMPTS:
            raise _integrity("回滚尝试记录不连续或超出上限")
        if phase == "completed":
            if attempts:
                raise _integrity("已完成请求不应存在回滚尝试")
        else:
            if not attempts or any(attempt.status not in {"failed", "verified"} for attempt in attempts):
                raise _integrity("回滚尝试记录不合法")
            verified = [attempt for attempt in attempts if attempt.status == "verified"]
            if len(verified) != 1 or attempts[-1].status != "verified":
                raise _integrity("回滚终态缺少唯一已验证尝试")
            if document["rollback_attempt"] != attempts[-1].attempt_no:
                raise _integrity("恢复回执回滚尝试与已验证记录不一致")
        if guard is not None:
            guard.check()
        projection = dict(document)
        projection["authority"] = "authoritative"
        projection["control_phase"] = phase
        projected_payload = canonical_bytes(projection)
        if len(projected_payload) > MAX_RECEIPT_BYTES:
            raise _integrity("恢复回执超出大小上限")
        return projection, _sha(projected_payload)

    def _publish_terminal_best_effort(self, request_id: str, view: Any | None = None) -> str | None:
        """Best-effort authoritative receipt publication after a durable terminal transition."""
        try:
            current = view if view is not None else self._request(request_id)
            if current.phase not in _RECEIPT_OUTCOME_DIRECTION:
                return None
            projection, projected_sha = self._validated_terminal_receipt(request_id, current)
        except Exception:
            return None
        try:
            path = self._receipt_path(request_id, projection["outcome"])
            expected_payload = canonical_bytes(projection)
            if _lexists(path):
                existing = read_private_bytes(path, max_bytes=MAX_RECEIPT_BYTES)
                if existing == expected_payload:
                    return projected_sha
            protection = ProtectionDescriptor(
                protection_id=projection["protection_id"],
                request_id=request_id,
                manifest_sha256=projection["manifest_sha256"],
                database_bytes=0,
                file_count=0,
                total_bytes=0,
                stored_bytes=0,
            )
            written_sha = self._mark_receipt_authoritative(
                request_id,
                outcome=projection["outcome"],
                direction=projection["direction"],
                protection=protection,
                binding_digest=projection["binding_digest"],
                plan_sha256=projection["plan_sha256"],
                state_digest=projection["state_digest"],
                generation=projection["generation"],
                control_phase=projection["control_phase"],
                rollback_attempt=projection["rollback_attempt"],
                created_at=projection["created_at"],
            )
            return projected_sha if written_sha == projected_sha else None
        except Exception:
            return None

    def _pre_trees_for(self, request_id: str, layout: RecoveryLayout, guard: WorkGuard | None = None) -> _PreviousTrees:
        cached = self._pre_trees.get(request_id)
        if cached is not None:
            return cached
        previous = self._snapshot_previous_trees(layout, guard)
        self._pre_trees[request_id] = previous
        return previous

    # --- readiness callback ----------------------------------------------

    def _run_readiness(
        self,
        *,
        direction: str,
        database_path: Path,
        request_id: str,
        binding_digest: str,
        state_digest: str,
        plan_sha256: str,
        generation: str,
        source_identity: str,
        proof_metadata: TargetAdminProof | None,
        previous_admin: RecoveryActor | None,
        expected_principal: int,
        guard: WorkGuard | None = None,
    ) -> RecoveryReadinessProof:
        active = guard or WorkGuard()
        active.check()
        context = RecoveryReadinessContext(
            direction=direction,
            database_path=database_path,
            request_id=request_id,
            binding_digest=binding_digest,
            state_digest=state_digest,
            plan_sha256=plan_sha256,
            generation=generation,
            source_identity=source_identity,
            proof_metadata=proof_metadata,
            previous_admin=previous_admin,
        )
        result = self._callbacks.verify_admin_readiness(context)
        active.check()
        if not isinstance(result, RecoveryReadinessProof):
            raise _integrity("管理员就绪证明不可确认")
        if (
            result.direction != direction
            or result.verified is not True
            or result.binding_digest != binding_digest
            or result.state_digest != state_digest
            or type(result.principal_user_id) is not int
            or result.principal_user_id != expected_principal
        ):
            raise _integrity("管理员就绪证明与激活方向不一致")
        return result

    def _verify_states_match_plan(
        self, database_path: Path, plan: ActivationPlan, guard: WorkGuard | None = None
    ) -> None:
        states = _read_design_states(database_path, guard)
        plan_map = {item.project_id: (item.incarnation, item.revision) for item in plan.states}
        for pid in states:
            if pid not in plan_map or states[pid] != plan_map[pid]:
                raise _integrity("激活后项目设计状态与固定计划不一致")

    # --- apply / switch / rollback ---------------------------------------

    def _authoritative_terminal(self, request_id: str, view) -> RecoveryOutcome | None:
        """Resolve an already durable terminal control phase without new side effects."""
        if view.phase not in _RECEIPT_OUTCOME_DIRECTION:
            return None
        receipt_sha = None
        projection_generation = None
        try:
            projection, sha = self._validated_terminal_receipt(request_id, view)
            receipt_sha = sha
            projection_generation = projection["generation"]
        except Exception:
            pass
        rollback_attempt = None
        if view.phase == "rolled_back":
            try:
                verified = [
                    attempt for attempt in self._control.list_attempts(request_id) if attempt.status == "verified"
                ]
                if verified:
                    rollback_attempt = verified[-1].attempt_no
            except Exception:
                pass
        if view.phase == "completed":
            return RecoveryOutcome(
                phase="completed",
                direction="target",
                request_id=request_id,
                generation=projection_generation,
                receipt_sha256=receipt_sha,
            )
        return RecoveryOutcome(
            phase="rolled_back",
            direction="rollback",
            request_id=request_id,
            generation=projection_generation,
            receipt_sha256=receipt_sha,
            rollback_attempt=rollback_attempt,
        )

    @staticmethod
    def _validated_fallback_generation(view: Any, fallback_generation: str | None) -> str | None:
        if fallback_generation is None:
            return None
        if type(fallback_generation) is not str or not is_hex_id(fallback_generation, 64):
            raise _integrity("恢复终态代际回退值不合法")
        if type(view.generation) is str and fallback_generation == view.generation:
            raise _integrity("恢复终态代际不能回退到栅栏前代际")
        return fallback_generation

    def _terminal_outcome_after_publish(
        self, request_id: str, view: Any, fallback_generation: str | None = None
    ) -> RecoveryOutcome | None:
        authoritative = self._authoritative_terminal(request_id, view)
        if authoritative is None:
            return None
        projection_generation = authoritative.generation
        fallback = self._validated_fallback_generation(view, fallback_generation)
        if projection_generation is not None and fallback is not None and projection_generation != fallback:
            raise _integrity("恢复终态代际证据不一致")
        published = self._publish_terminal_best_effort(request_id, view)
        generation = projection_generation or fallback
        if view.phase == "completed":
            return RecoveryOutcome(
                phase="completed",
                direction="target",
                request_id=request_id,
                generation=generation,
                receipt_sha256=published,
            )
        return RecoveryOutcome(
            phase="rolled_back",
            direction="rollback",
            request_id=request_id,
            generation=generation,
            receipt_sha256=published,
            rollback_attempt=authoritative.rollback_attempt,
        )

    def _finalize_target(
        self,
        request_id: str,
        *,
        view,
        previous_admin: RecoveryActor,
        protection: ProtectionDescriptor,
        snapshot,
        new_snapshot,
        pair: ActivationPlanPair,
        pair_record: Any,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        stage_info: _StageInfo,
        runtime_fp: str,
        guard: WorkGuard,
        overall_deadline: float | None,
    ) -> RecoveryOutcome:
        """Target completion/finalization after the switch; every failure is fenced policy."""
        try:
            guard.check()
            self._control.transition_request(request_id, to_phase="verifying")
            verify_guard = self._guard("verify", overall_deadline=overall_deadline)
            active_db = Path(self._config.db_path)
            report = verify_candidate_database(
                active_db,
                expected_schema_fingerprint=runtime_fp,
                source_logical_names=set(stage_info.logical_names),
                deadline=verify_guard.deadline,
                stop=verify_guard.stop,
                clock=verify_guard.clock,
                phase=None,
            )
            if report.database_bytes <= 0:
                raise _integrity("激活后数据库不可用")
            self._verify_states_match_plan(active_db, pair.target, verify_guard)
            if _unrevoked_credentials(active_db, verify_guard) != 0:
                raise _integrity("激活后仍有未撤销 Agent 凭据")
            self._verify_target_trees(layout, request_id, stage_info.files_meta, stage_kind=False, guard=verify_guard)
            proof_metadata = self._control_target_proof(request_id)
            self._run_readiness(
                direction="target",
                database_path=active_db,
                request_id=request_id,
                binding_digest=pair.binding_digest,
                state_digest=pair.target.state_digest,
                plan_sha256=pair.target_record.plan_sha256,
                generation=new_snapshot.generation,
                source_identity=protection.manifest_sha256,
                proof_metadata=proof_metadata,
                previous_admin=None,
                expected_principal=proof_metadata.target_user_id,
                guard=verify_guard,
            )
            assert pair_record is not None
            self._control.activate_retained_pair(
                pair_record.pair_id,
                protection_id=protection.protection_id,
                old_generation_id=_pair_old_generation_id(snapshot.generation),
            )
            _receipt_path, receipt_sha = self._write_receipt(
                request_id,
                outcome="completed",
                direction="target",
                protection=protection,
                binding_digest=pair.binding_digest,
                plan_sha256=pair.target_record.plan_sha256,
                state_digest=pair.target.state_digest,
                generation=new_snapshot.generation,
                control_phase="verifying",
                authority="tentative",
            )
            verify_guard.check()
            try:
                self._control.transition_request(request_id, to_phase="completed")
            except SystemRecoveryError as exc:
                if exc.code == SYSTEM_RECOVERY_OUTCOME_UNKNOWN:
                    raise
                current = self._request(request_id)
                if current.phase == "completed":
                    receipt_sha = self._publish_terminal_best_effort(request_id, current)
                    return RecoveryOutcome(
                        phase="completed",
                        direction="target",
                        request_id=request_id,
                        generation=new_snapshot.generation,
                        receipt_sha256=receipt_sha,
                    )
                raise
            receipt_sha = self._publish_terminal_best_effort(request_id)
            return RecoveryOutcome(
                phase="completed",
                direction="target",
                request_id=request_id,
                generation=new_snapshot.generation,
                receipt_sha256=receipt_sha,
            )
        except BaseException as target_exc:
            if isinstance(target_exc, SystemRecoveryError) and target_exc.code == SYSTEM_RECOVERY_OUTCOME_UNKNOWN:
                current = self._request(request_id)
                outcome = self._terminal_outcome_after_publish(
                    request_id, current, fallback_generation=new_snapshot.generation
                )
                if outcome is not None:
                    return outcome
                raise SystemRecoveryError(
                    SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
                    "恢复结果未确认，请检查当前状态",
                    500,
                ) from target_exc
            try:
                current = self._request(request_id)
            except SystemRecoveryError:
                current = view
            outcome = self._terminal_outcome_after_publish(
                request_id, current, fallback_generation=new_snapshot.generation
            )
            if outcome is not None:
                return outcome
            try:
                return self._rollback_after_fence(
                    request_id=request_id,
                    view=current,
                    previous_admin=previous_admin,
                    protection=protection,
                    snapshot=snapshot,
                    new_snapshot=new_snapshot,
                    pair=pair,
                    pair_record=pair_record,
                    layout=layout,
                    previous=previous,
                    already_fenced=False,
                    overall_deadline=overall_deadline,
                )
            except BaseException as rollback_exc:
                raise rollback_exc from target_exc

    def _require_scratch_room(self) -> _LiveSizes:
        live = _live_database_sizes(Path(self._config.db_path))
        free = scratch_free_bytes(self._config)
        if free < live.scratch + SCRATCH_MARGIN_BYTES:
            scratch = scratch_device(self._config)
            db = _lstat(Path(self._config.db_path)).st_dev
            raise _storage(_space_shortage(scratch, db, scratch, free, live.scratch + SCRATCH_MARGIN_BYTES))
        return live

    def _require_restore_peak_room(self, source: VerifiedSource, guard: WorkGuard) -> tuple[SpaceReport, _TargetSize]:
        """Estimate both peaks before creating the candidate or publishing the review."""
        layout = build_layout(self._config)
        active_db = layout.db.active
        _require_regular(active_db)
        current = read_database_h2_state(active_db)
        target = _TargetSize(
            _target_space_needs(source),
            read_database_h2_state(source.files["database/main.sqlite3"].source_path, immutable=True),
        )
        if not current.valid:
            raise _integrity("当前数据库的安全预算记录损坏，拒绝恢复")
        if not target.h2.valid:
            raise _integrity("恢复候选 H2 安全预算损坏，拒绝恢复")
        sizes = _preview_file_sizes(self._config, guard)
        guard.check()
        # Close the control connection (including transient WAL/SHM) before sampling any volume.
        retained = self._control.count_retained_pairs()
        self._require_scratch_room()
        live = _live_database_sizes(active_db)
        protection = _copy_sizes(live.scratch, sizes.items())
        report = self._check_peak(layout, live, protection, current, target, retained=retained, preview=True)
        guard.check()
        return report, target

    def _check_peak(
        self,
        layout: RecoveryLayout,
        live: _LiveSizes,
        protection: _CopySizes,
        current: H2BudgetState,
        target: _TargetSize | None,
        *,
        retained: int,
        preview: bool,
    ) -> SpaceReport:
        """Group simultaneous allocations on each device before comparing the two moments."""
        scratch = scratch_device(self._config)
        current_reserve = h2_admission_reserve(current, current).reserve_bytes
        joint = h2_admission_reserve(current, target.h2).reserve_bytes if target else 0
        staged = target.sizes.by_device(layout) if target else {}
        review = _CONTROL_BYTES if preview else 0
        saved = protection.by_device(layout)
        first = {dev: size + _SPACE_OVERHEAD_BYTES - _COPY_METADATA_FLOOR for dev, size in saved.items()}
        first[scratch] = first.get(scratch, SCRATCH_MARGIN_BYTES) + live.scratch
        peak = {}
        for device, initial in first.items():
            second = 0
            if target:
                later = staged.get(device, 0) + _STAGE_OVERHEAD_BYTES
                if device == scratch:
                    # The verification copy is removed before T, R and the plans can coexist.
                    candidate = target.sizes.database + SCRATCH_MARGIN_BYTES
                    later = max(later + live.rollback, candidate)
                second = saved.get(device, 0) + MAX_MANIFEST_BYTES + _CONTROL_BYTES + later
            db = device == layout.db.device
            peak[device] = review + _peak_bytes(initial, current_reserve if db else 0, second, joint if db else 0)
        return self._admit_devices(layout, peak, retained)

    def _check_remaining(
        self, layout: RecoveryLayout, retained: int, reserve: int, *, target: _CopySizes | None = None
    ) -> None:
        """P exists. Stage needs T + R and both plans; immediately before fencing only R remains."""
        remaining = target.by_device(layout) if target else {spec.device: 0 for spec in layout.namespaces}
        scratch = scratch_device(self._config)
        remaining[scratch] = remaining.get(scratch, 0) + _live_database_sizes(layout.db.active).rollback
        remaining[layout.db.device] += reserve
        overhead = _STAGE_OVERHEAD_BYTES if target else _CONTROL_BYTES
        self._admit_devices(layout, {device: size + overhead for device, size in remaining.items()}, retained)

    def _admit_devices(self, layout: RecoveryLayout, peak: dict[int, int], retained: int) -> SpaceReport:
        free = self._free_bytes_for_layout(layout)
        free.update({dev: scratch_free_bytes(self._config) for dev in peak.keys() - free.keys()})
        # Reserves are in the moments; admission adds one floor per allocating device.
        admission = evaluate_space_admission(
            needs={str(dev): DeviceNeed(dev, size) for dev, size in peak.items()},
            free_bytes=free,
            reserves={},
            retained_pairs=retained,
            shortage_detail=lambda dev, available, required: _space_shortage(
                dev, layout.db.device, scratch_device(self._config), available, required
            ),
        )
        reports = [SpaceReport(dev, free[dev], item.required_free) for dev, item in admission.per_device.items()]
        return min(reports, key=lambda report: (report.free_bytes - report.required_bytes, report.device))

    def lowest_free_bytes(self) -> int:
        """Free space of the fullest volume a restore writes to; an observation only."""
        volumes = self._free_bytes_for_layout(build_layout(self._config)).values()
        return min(*volumes, scratch_free_bytes(self._config))

    def check_actor(self, actor: RecoveryActor) -> None:
        """The accepting administrator must still be a current administrator of this generation."""
        if self._session.provider.snapshot().generation != actor.generation:
            raise _stale("当前管理员会话已失效")
        self._require_current_admin(actor)

    def check_before_fence(self, request_id: str, *, previous_admin: RecoveryActor) -> None:
        """Refuse while an abort is still possible when the live database no longer equals its protection.

        A later rollback puts back the live database and proves it against this protection,
        so a write between the two would block the request after a crash.
        """
        self._require_ready()
        guard = self._guard("verify")
        view = self._request(request_id)
        if view.phase != "staged_verified":
            raise _stale("当前请求不在目标已验证阶段")
        self._validate_actor(view, previous_admin)
        self._require_current_admin(previous_admin)
        protection, snapshot = self._protection_for_request(request_id, guard)
        pair = self._load_plan_pair(
            request_id, expected_binding=self._activation_binding(request_id, view, protection, snapshot)
        )
        layout = build_layout(self._config)
        protection_db = layout.db.artifact_path("protection", protection.protection_id)
        if not compare_with_protection(layout.db.active, protection_db, pair.rollback, guard).previous:
            raise _stale("保护完成后业务数据库又有变化，恢复已停止")

    def apply_recovery(
        self,
        request_id: str,
        *,
        previous_admin: RecoveryActor,
        target_admin_proof: TargetAdminProof,
        already_fenced: bool = False,
        enter_fence: Callable[[], None] | None = None,
    ) -> RecoveryOutcome:
        """Switch to the staged target; ``enter_fence`` may refuse until right before the fence."""
        self._require_ready()
        overall_deadline = self._clock() + PHASE_SECONDS["overall"]
        guard = self._guard("switch" if already_fenced else "verify", overall_deadline=overall_deadline)
        guard.check()
        view = self._request(request_id)
        self._validate_actor(view, previous_admin)
        self._validate_target_proof(view, target_admin_proof)
        protection, snapshot = self._protection_for_request(request_id, guard)
        pair = self._load_plan_pair(
            request_id,
            expected_binding=self._activation_binding(request_id, view, protection, snapshot),
        )
        layout = build_layout(self._config)
        if already_fenced:
            if view.phase != "auth_fenced":
                raise _stale("当前请求不在已认证栅栏阶段")
            new_snapshot = self._session.provider.snapshot()
            if (
                new_snapshot.installation_id != snapshot.installation_id
                or new_snapshot.control_id != snapshot.control_id
                or new_snapshot.counter != snapshot.counter + 1
            ):
                raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际栅栏状态不一致", 409)
            previous = self._pre_trees_for(request_id, layout, guard)
            pair_record = self._control.record_retained_pair(request_id)
            return self._rollback_after_fence(
                request_id=request_id,
                view=view,
                previous_admin=previous_admin,
                protection=protection,
                snapshot=snapshot,
                new_snapshot=new_snapshot,
                pair=pair,
                pair_record=pair_record,
                layout=layout,
                previous=previous,
                already_fenced=True,
                overall_deadline=overall_deadline,
            )
        if view.phase != "staged_verified":
            raise _stale("当前请求不在目标已验证阶段")
        provider_snapshot = self._session.provider.snapshot()
        if provider_snapshot != snapshot:
            raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际已变化，请重新验证", 409)
        stage_info = self._ensure_stage_info(request_id, guard)
        protection_db = layout.db.artifact_path("protection", protection.protection_id)
        runtime_fp = database_schema_fingerprint(protection_db, guard=guard)
        current_report = verify_candidate_database(
            protection_db,
            expected_schema_fingerprint=runtime_fp,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
            phase=None,
        )
        reserve = h2_admission_reserve(current_report.h2, stage_info.target_h2)
        retained = self._control.count_retained_pairs_for_admission(request_id)
        self._check_remaining(layout, retained, reserve.reserve_bytes)
        previous = self._pre_trees_for(request_id, layout, guard)
        guard.check()
        switch_guard = self._guard("switch", overall_deadline=overall_deadline)
        switch_guard.check()
        self._write_switch_plan(request_id, layout, previous, snapshot.generation)
        switch_guard.check()
        if enter_fence is not None:
            enter_fence()
        new_snapshot = self._session.provider.fence(request_id=request_id)
        pair_record = None
        try:
            pair_record = self._control.record_retained_pair(request_id)
            self._control.transition_request(request_id, to_phase="switching")
            stage_db = layout.db.artifact_path("stage", request_id)
            self._write_activation_intent(
                request_id, pair.target, pair.target_record, new_snapshot.generation, guard=switch_guard
            )
            switch_guard.check()
            try:
                apply_fixed_activation_plan(
                    stage_db,
                    pair.target,
                    self._callbacks.soft_revoke_agent_credentials,
                    expected_plan_sha256=pair.target_record.plan_sha256,
                )
            except ActivationPlanError as exc:
                raise _integrity("目标激活计划应用失败") from exc
            switch_guard.check()
            self._switch_resources(request_id, layout, switch_guard)
        except BaseException as target_exc:
            try:
                return self._rollback_after_fence(
                    request_id=request_id,
                    view=view,
                    previous_admin=previous_admin,
                    protection=protection,
                    snapshot=snapshot,
                    new_snapshot=new_snapshot,
                    pair=pair,
                    pair_record=pair_record,
                    layout=layout,
                    previous=previous,
                    already_fenced=False,
                    overall_deadline=overall_deadline,
                )
            except BaseException as rollback_exc:
                raise rollback_exc from target_exc
        return self._finalize_target(
            request_id,
            view=view,
            previous_admin=previous_admin,
            protection=protection,
            snapshot=snapshot,
            new_snapshot=new_snapshot,
            pair=pair,
            pair_record=pair_record,
            layout=layout,
            previous=previous,
            stage_info=stage_info,
            runtime_fp=runtime_fp,
            guard=switch_guard,
            overall_deadline=overall_deadline,
        )

    def _rollback_after_fence(
        self,
        *,
        request_id: str,
        view,
        previous_admin: RecoveryActor,
        protection: ProtectionDescriptor,
        snapshot,
        new_snapshot,
        pair: ActivationPlanPair,
        pair_record: Any,
        layout: RecoveryLayout,
        previous: _PreviousTrees,
        already_fenced: bool,
        process_instance_id: str | None = None,
        overall_deadline: float | None = None,
    ) -> RecoveryOutcome:
        discard_private_copy(self._config, request_id)
        interrupted = self._rollback_was_interrupted(request_id, layout, previous, pair.rollback)
        protection_db = layout.db.artifact_path("protection", protection.protection_id)
        attempt = self._control.begin_rollback_attempt(request_id, process_instance_id=process_instance_id)
        attempt_remaining = _attempt_deadline_remaining(attempt)
        effective_rollback_deadline = self._clock() + min(
            PHASE_SECONDS["rollback"],
            attempt_remaining if attempt_remaining is not None else PHASE_SECONDS["rollback"],
        )
        guard = self._guard(
            "rollback",
            overall_deadline=(
                min(overall_deadline, effective_rollback_deadline)
                if overall_deadline is not None
                else effective_rollback_deadline
            ),
        )
        try:
            if interrupted:
                prove_interrupted_rollback(
                    self._config,
                    live_db=layout.db.active,
                    protection_db=protection_db,
                    plan=pair.rollback,
                    guard=guard,
                )
                self._restore_previous_namespaces(request_id, layout, previous, guard, attempt.attempt_no)
            else:
                self._restore_previous_resources(
                    request_id,
                    layout,
                    previous,
                    guard,
                    rollback_plan=pair.rollback,
                    attempt_no=attempt.attempt_no,
                )
            self._verify_previous_dirs(
                layout,
                previous,
                guard=guard,
                lineage="pre",
                rollback_plan=pair.rollback,
                companions_proven=interrupted,
            )
            active_db = Path(self._config.db_path)
            _require_regular(active_db, "回滚前的业务数据库不合法")
            self._write_activation_intent(
                request_id, pair.rollback, pair.rollback_record, new_snapshot.generation, guard=guard
            )
            guard.check()
            try:
                apply_fixed_activation_plan(
                    active_db,
                    pair.rollback,
                    self._callbacks.soft_revoke_agent_credentials,
                    expected_plan_sha256=pair.rollback_record.plan_sha256,
                )
            except ActivationPlanError as exc:
                raise _integrity("回滚激活计划应用失败") from exc
            guard.check()
            self._verify_previous_dirs(layout, previous, guard=guard, lineage="rollback", rollback_plan=pair.rollback)
            runtime_fp = database_schema_fingerprint(protection_db, guard=guard)
            report = verify_candidate_database(
                active_db,
                expected_schema_fingerprint=runtime_fp,
                deadline=guard.deadline,
                stop=guard.stop,
                clock=guard.clock,
                phase=None,
            )
            if report.database_bytes <= 0:
                raise _integrity("回滚后数据库不可用")
            self._verify_states_match_plan(active_db, pair.rollback, guard)
            if _unrevoked_credentials(active_db, guard) != 0:
                raise _integrity("回滚后仍有未撤销 Agent 凭据")
            self._run_readiness(
                direction="rollback",
                database_path=active_db,
                request_id=request_id,
                binding_digest=pair.binding_digest,
                state_digest=pair.rollback.state_digest,
                plan_sha256=pair.rollback_record.plan_sha256,
                generation=new_snapshot.generation,
                source_identity=protection.manifest_sha256,
                proof_metadata=None,
                previous_admin=previous_admin,
                expected_principal=previous_admin.user_id,
                guard=guard,
            )
            if pair_record is None:
                pair_record = self._control.record_retained_pair(request_id)
            self._control.activate_retained_pair(
                pair_record.pair_id,
                protection_id=protection.protection_id,
                old_generation_id=_pair_old_generation_id(snapshot.generation),
            )
            _receipt_path, receipt_sha = self._write_receipt(
                request_id,
                outcome="rolled_back",
                direction="rollback",
                protection=protection,
                binding_digest=pair.binding_digest,
                plan_sha256=pair.rollback_record.plan_sha256,
                state_digest=pair.rollback.state_digest,
                generation=new_snapshot.generation,
                control_phase="rolling_back",
                rollback_attempt=attempt.attempt_no,
                authority="tentative",
            )
            guard.check()
            self._control.complete_rollback_attempt(
                request_id,
                attempt.attempt_no,
                process_instance_id=process_instance_id,
            )
            receipt_sha = self._publish_terminal_best_effort(request_id)
        except BaseException as exc:
            current = None
            try:
                current = self._request(request_id)
            except SystemRecoveryError:
                current = None
            if current is not None and current.phase in {"rolled_back", "blocked"}:
                outcome = self._terminal_outcome_after_publish(
                    request_id, current, fallback_generation=new_snapshot.generation
                )
                if outcome is not None:
                    return outcome
            if current is not None and current.phase == "rolling_back":
                try:
                    self._control.fail_rollback_attempt(
                        request_id,
                        attempt.attempt_no,
                        detail_code="rollback_failed",
                        process_instance_id=process_instance_id,
                    )
                except Exception:
                    pass
            if isinstance(exc, SystemRecoveryError):
                raise
            raise _storage("恢复回滚失败") from exc
        return RecoveryOutcome(
            phase="rolled_back",
            direction="rollback",
            request_id=request_id,
            generation=new_snapshot.generation,
            receipt_sha256=receipt_sha,
            rollback_attempt=attempt.attempt_no,
        )

    def abort_before_switch(self, request_id: str) -> RecoveryOutcome:
        self._require_ready()
        # Bounded by time only: the stop that causes an abort must not interrupt it.
        guard = self._guard("preflight", stop=lambda: False)
        guard.check()
        view = self._request(request_id)
        if view.phase not in PRE_FENCE_PHASES:
            raise _stale("认证栅栏已提交，只能执行回滚类恢复")
        protection, snapshot = self._protection_for_request(request_id, guard)
        provider_snapshot = self._session.provider.snapshot()
        if provider_snapshot != snapshot:
            raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际已变化，不能中止", 409)
        probe = probe_control(self._config)
        if (
            not probe.present
            or probe.install is None
            or probe.install.state != "initialized"
            or probe.generation is None
        ):
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复安装状态不安全", 409)
        generation = probe.generation
        try:
            marker = read_marker(self._config)
        except SystemRecoveryError as exc:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复锚点不可确认", 409) from exc
        if marker is None:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复锚点缺失", 409)
        if generation.prepared_generation is not None:
            if generation.prepared_request_id != request_id:
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "存在其他未解决的代际准备记录", 409)
            if marker.fence_counter == generation.prepared_counter:
                raise _stale("认证栅栏已越过锚点，只能执行回滚类恢复")
            if (
                marker.fence_counter != generation.active_counter
                or generation.prepared_counter != generation.active_counter + 1
            ):
                raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际计数不一致", 409)
            self._control.abort_generation_fence()
            probe = probe_control(self._config)
            if probe.generation is None:
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复代际记录缺失", 409)
            generation = probe.generation
        if (
            marker.fence_counter != snapshot.counter
            or generation.active_counter != snapshot.counter
            or generation.active_generation != snapshot.generation
            or marker.installation_id != snapshot.installation_id
            or marker.control_id != snapshot.control_id
        ):
            raise _stale("认证栅栏或安装锚点已变化，不能中止")
        # Re-read request after fence preparation resolution; terminal/stale refuses.
        current = self._request(request_id)
        if current.phase not in PRE_FENCE_PHASES:
            raise _stale("恢复请求阶段已变化，不能中止")
        guard.check()
        _path, receipt_sha = self._write_receipt(
            request_id,
            outcome="aborted_before_switch",
            direction="pre_fence_abort",
            protection=protection,
            binding_digest=None,
            plan_sha256=None,
            state_digest=None,
            generation=snapshot.generation,
            control_phase=current.phase,
            rollback_attempt=None,
            authority="tentative",
        )
        self._control.transition_request(request_id, to_phase="aborted_before_switch")
        try:
            receipt_sha = self._mark_receipt_authoritative(
                request_id,
                outcome="aborted_before_switch",
                direction="pre_fence_abort",
                protection=protection,
                binding_digest=None,
                plan_sha256=None,
                state_digest=None,
                generation=snapshot.generation,
                control_phase="aborted_before_switch",
                rollback_attempt=None,
            )
        except Exception:
            receipt_sha = None
        return RecoveryOutcome(
            phase="aborted_before_switch",
            direction="pre_fence_abort",
            request_id=request_id,
            generation=snapshot.generation,
            receipt_sha256=receipt_sha,
        )

    def read_authoritative_receipt(
        self,
        request_id: str,
        *,
        expected_outcome: str | None = None,
        expected_direction: str | None = None,
        expected_generation: str | None = None,
    ) -> dict[str, Any] | None:
        """Return a validated terminal projection without mutating receipt files.

        A valid tentative sidecar or authoritative receipt is accepted only after all
        independent control/plan/protection/generation/attempt bindings validate; the
        returned projection always reports authoritative terminal fields.
        """
        self._require_ready()
        guard = self._guard("verify")
        guard.check()
        view = self._request(request_id)
        if view.phase not in _RECEIPT_OUTCOME_DIRECTION:
            return None
        projection, _projected_sha = self._validated_terminal_receipt(request_id, view, guard=guard)
        if expected_outcome is not None and projection["outcome"] != expected_outcome:
            raise _integrity("恢复回执结果与请求方向不一致")
        if expected_direction is not None and projection["direction"] != expected_direction:
            raise _integrity("恢复回执方向不一致")
        if expected_generation is not None and projection["generation"] != expected_generation:
            raise _integrity("恢复回执代际不一致")
        return projection

    def verify_protection_manifest(self, protection_id: str, manifest_sha256: str) -> bool:
        self._require_ready()
        guard = self._guard("verify")
        guard.check()
        trusted = current_trusted_snapshot(self._config, guard)
        loaded = load_protection(
            self._config,
            protection_id,
            manifest_sha256,
            snapshot=trusted,
            deadline=guard.deadline,
            stop=guard.stop,
            clock=guard.clock,
        )
        loaded.close()
        return True


# --- startup resume callback (B final / C contract) -----------------------


def resume_incomplete_recovery(
    context: StartupRecoveryContext,
    *,
    callbacks: RecoverySecurityCallbacks,
    process_instance_id: str | None = None,
) -> RecoveryResumeOutcome:
    """Resolve one interrupted recovery before B proves quiescent reopen.

    Pre-fence only (no marker advance/committed fence) closes as proven abort;
    any marker-advanced or committed fence always selects fixed-plan rollback.
    """
    if not isinstance(context, StartupRecoveryContext):
        raise _invalid("启动恢复上下文不合法")
    if (
        not isinstance(callbacks, RecoverySecurityCallbacks)
        or not callable(callbacks.soft_revoke_agent_credentials)
        or not callable(callbacks.verify_admin_readiness)
    ):
        raise _invalid("缺少恢复安全回调")
    if process_instance_id is not None and not is_hex_id(process_instance_id, 32):
        raise _invalid("启动进程标识不合法")
    config = context.config
    layout = build_layout(config)
    control = SystemRecoveryControl(config)
    try:
        probe = probe_control(config)
        if (
            not probe.present
            or probe.install is None
            or probe.generation is None
            or probe.install.state != "initialized"
        ):
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复安装状态不安全", 409)
        marker = read_marker(config)
        if marker is None:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复锚点缺失", 409)
        if marker.installation_id != probe.install.installation_id or marker.control_id != probe.install.control_id:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复锚点身份不一致", 409)
        generation = probe.generation
        pending_marker_advanced = False
        if generation.prepared_generation is not None:
            if marker.fence_counter == generation.prepared_counter:
                pending_marker_advanced = True
            elif marker.fence_counter == generation.active_counter:
                control.abort_generation_fence()
                probe = probe_control(config)
                if probe.generation is None:
                    raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复代际记录缺失", 409)
                generation = probe.generation
            else:
                raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际计数不一致", 409)
        elif marker.fence_counter != generation.active_counter:
            raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际计数不一致", 409)
        requests = control.list_requests(limit=100)
        active = [
            item
            for item in requests.items
            if item.phase not in {"completed", "aborted_before_switch", "rolled_back", "blocked"}
        ]
        if not active:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "存在恢复产物但没有活动请求", 409)
        if len(active) != 1:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "存在多个活动恢复请求", 409)
        view = active[0]
        request_id = view.request_id
        committed_fence = pending_marker_advanced or view.phase in {
            "auth_fenced",
            "switching",
            "verifying",
            "rolling_back",
        }
        if not committed_fence and view.phase not in PRE_FENCE_PHASES:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复请求阶段状态不明确", 409)
        protection: ProtectionDescriptor | None = None
        manifest_snapshot: GenerationSnapshot | None = None
        try:
            protection_id, manifest_sha, manifest, manifest_snapshot = read_request_protection_metadata(
                config, request_id
            )
        except SystemRecoveryError as exc:
            if exc.code != SYSTEM_RECOVERY_NOT_FOUND or view.phase not in {
                "accepted",
                "admission_closed",
                "quiescent",
            }:
                raise
        else:
            prov = manifest["provenance"]
            if (
                manifest["request_id"] != request_id
                or prov["configured_installation_id"] != configured_installation_id(config)
                or probe.install is None
                or prov["installation_id"] != probe.install.installation_id
                or prov["control_id"] != probe.install.control_id
                or type(view.generation) is not str
                or prov["generation"] != view.generation
            ):
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复保护集与请求前态身份不一致", 409)
            protection = ProtectionDescriptor(
                protection_id=protection_id,
                request_id=request_id,
                manifest_sha256=manifest_sha,
                database_bytes=int(manifest["database"]["bytes"]),
                file_count=len(manifest["files"]),
                total_bytes=int(manifest["database"]["bytes"])
                + sum(int(item["byte_count"]) for item in manifest["files"]),
                stored_bytes=int(manifest["database"]["bytes"])
                + sum(int(item["byte_count"]) for item in manifest["files"]),
            )
        if pending_marker_advanced:
            if generation.prepared_request_id != request_id:
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "待提交代际栅栏属于其他请求", 409)
            if generation.prepared_generation is None or generation.prepared_counter is None:
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "代际准备记录不完整", 409)
            control.complete_generation_fence(
                expected_counter=generation.prepared_counter,
                expected_generation=generation.prepared_generation,
            )
            probe = probe_control(config)
            if probe.generation is None or probe.install is None:
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复代际记录缺失", 409)
            generation = probe.generation
            marker = read_marker(config)
            if marker is None:
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复锚点缺失", 409)
        if not committed_fence:
            expected_generation = (
                manifest_snapshot.generation if manifest_snapshot is not None else generation.active_generation
            )
            expected_counter = manifest_snapshot.counter if manifest_snapshot is not None else generation.active_counter
            if (
                generation.active_generation != expected_generation
                or generation.active_counter != expected_counter
                or marker.fence_counter != expected_counter
                or (
                    manifest_snapshot is not None
                    and (
                        marker.installation_id != manifest_snapshot.installation_id
                        or marker.control_id != manifest_snapshot.control_id
                        or manifest_snapshot.counter != generation.active_counter
                        or manifest_snapshot.generation != generation.active_generation
                    )
                )
            ):
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复前态身份不一致", 409)
            if protection is not None and manifest_snapshot is not None:
                trusted = GenerationSnapshot(
                    installation_id=probe.install.installation_id,
                    control_id=probe.install.control_id,
                    counter=generation.active_counter,
                    generation=generation.active_generation,
                )
                loaded = load_protection(
                    config,
                    protection.protection_id,
                    protection.manifest_sha256,
                    snapshot=trusted,
                )
                loaded.close()
            if _has_old_artifacts(layout, request_id):
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复前态存在切换产物", 409)
            _path, _sha_value = _resume_write_abort_receipt(
                config, request_id, protection, generation.active_generation
            )
            control.transition_request(request_id, to_phase="aborted_before_switch")
            try:
                _resume_write_abort_receipt(
                    config,
                    request_id,
                    protection,
                    generation.active_generation,
                    authority="authoritative",
                )
            except Exception:
                pass
            return RecoveryResumeOutcome(
                completed=True,
                quiescent=True,
                direction="pre_fence_abort",
                detail_code="",
            )
        if protection is None or manifest_snapshot is None:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复保护证据缺失", 409)
        if (
            marker.installation_id != manifest_snapshot.installation_id
            or marker.control_id != manifest_snapshot.control_id
            or marker.fence_counter != generation.active_counter
            or generation.active_counter != manifest_snapshot.counter + 1
            or generation.active_generation == manifest_snapshot.generation
        ):
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复栅栏身份不一致", 409)
        previous = _load_resume_previous_trees(config, request_id, manifest_snapshot.generation)
        helper = SystemRecoveryService.__new__(SystemRecoveryService)
        helper._config = config
        helper._control = control
        helper._callbacks = callbacks
        helper._clock = time.monotonic
        helper._stop = None
        helper._protections = {request_id: (protection, manifest_snapshot)}
        helper._stages = {}
        helper._plans = {}
        helper._pre_trees = {request_id: previous}
        expected_binding = helper._activation_binding(request_id, view, protection, manifest_snapshot)
        pair = helper._load_plan_pair(request_id, expected_binding=expected_binding, cache=False)
        helper._plans = {request_id: pair}
        previous_admin = RecoveryActor(
            user_id=view.actor_user_id,
            username=view.actor_username,
            auth_version=view.actor_auth_version,
            generation=view.generation,
        )
        new_snapshot = GenerationSnapshot(
            installation_id=probe.install.installation_id,
            control_id=probe.install.control_id,
            counter=generation.active_counter,
            generation=generation.active_generation,
        )
        loaded = load_protection(
            config,
            protection.protection_id,
            protection.manifest_sha256,
            snapshot=new_snapshot,
        )
        loaded.close()
        existing_pairs = control.list_retained_pairs(limit=100).items
        pair_record = next((item for item in existing_pairs if item.request_id == request_id), None)
        outcome = helper._rollback_after_fence(
            request_id=request_id,
            view=view,
            previous_admin=previous_admin,
            protection=protection,
            snapshot=manifest_snapshot,
            new_snapshot=new_snapshot,
            pair=pair,
            pair_record=pair_record,
            layout=layout,
            previous=previous,
            already_fenced=True,
            process_instance_id=process_instance_id,
        )
        return RecoveryResumeOutcome(
            completed=True,
            quiescent=True,
            direction="rollback",
            detail_code=outcome.phase,
        )
    finally:
        control.close()


def _has_old_artifacts(layout: RecoveryLayout, request_id: str) -> bool:
    db_spec = layout.db
    if any(
        _lexists(db_spec.artifact_path("old", request_id, companion=companion))
        for companion in (None, "-wal", "-shm", "-journal")
    ):
        return True
    return any(
        _lexists(layout.spec(kind).artifact_path("old", request_id))
        for kind in ("logos", "organization_logos", "history_objects")
    )


def _load_resume_previous_trees(config: AppConfig, request_id: str, expected_generation: str) -> _PreviousTrees:
    path = sidecar_directory(config, "plans") / f"switch-{request_id}.json"
    try:
        raw = read_private_bytes(path, max_bytes=MAX_PLAN_BYTES)
    except SystemRecoveryError as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单缺失", 409) from exc
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单不合法", 409) from exc
    if canonical_bytes(document) != raw:
        raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单不合法", 409)
    if (
        not isinstance(document, dict)
        or set(document) != {"format", "request_id", "generation", "namespaces", "db_companions", "created_at"}
        or document["format"] != _SWITCH_PLAN_FORMAT
        or document["request_id"] != request_id
        or document["generation"] != expected_generation
        or not isinstance(document["created_at"], str)
    ):
        raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单身份不一致", 409)
    namespaces = document["namespaces"]
    kinds = {"logos", "organization_logos", "history_objects"}
    if not isinstance(namespaces, dict) or set(namespaces) != kinds:
        raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单命名空间不合法", 409)
    dirs: dict[str, _DirSnapshot] = {}
    for kind in kinds:
        entry = namespaces[kind]
        if not isinstance(entry, dict) or set(entry) != {"present", "digest"}:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单命名空间不合法", 409)
        present = entry["present"]
        digest = entry["digest"]
        if type(present) is not bool:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单命名空间不合法", 409)
        if present:
            if not is_hex_id(digest, 64):
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单摘要不合法", 409)
        elif digest is not None:
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态清单摘要不合法", 409)
        dirs[kind] = _DirSnapshot(present=present, digest=digest, inventory=None)
    companions = document["db_companions"]
    if not isinstance(companions, dict) or not set(companions).issubset({"-wal", "-shm", "-journal"}):
        raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态伴随文件不合法", 409)
    for suffix, digest in companions.items():
        if not is_hex_id(digest, 64):
            raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "恢复切换前态伴随摘要不合法", 409)
    return _PreviousTrees(db_companions=dict(companions), dirs=dirs)


def _resume_write_abort_receipt(
    config: AppConfig,
    request_id: str,
    protection: ProtectionDescriptor | None,
    generation: str,
    *,
    authority: str = "tentative",
) -> tuple[Path, str]:
    payload = canonical_bytes(
        {
            "format": _RECEIPT_FORMAT,
            "outcome": "aborted_before_switch",
            "direction": "pre_fence_abort",
            "request_id": request_id,
            "protection_id": protection.protection_id if protection is not None else None,
            "manifest_sha256": protection.manifest_sha256 if protection is not None else None,
            "binding_digest": None,
            "plan_sha256": None,
            "state_digest": None,
            "generation": generation,
            "control_phase": "aborted_before_switch" if authority == "authoritative" else "pre_fence",
            "rollback_attempt": None,
            "authority": authority,
            "created_at": _timestamp(),
        }
    )
    directory = sidecar_directory(config, "receipts")
    path = directory / f"{request_id}-aborted.json"
    write_atomic_file(path, payload)
    return path, _sha(payload)


class SystemRecoveryStartupStorage:
    """B ``callbacks.storage`` adapter exposing ``resume_startup(context)``."""

    def __init__(
        self,
        *,
        callbacks: RecoverySecurityCallbacks,
        process_instance_id: str | None = None,
    ) -> None:
        if (
            not isinstance(callbacks, RecoverySecurityCallbacks)
            or not callable(callbacks.soft_revoke_agent_credentials)
            or not callable(callbacks.verify_admin_readiness)
        ):
            raise _invalid("缺少恢复安全回调")
        self._callbacks = callbacks
        self._process_instance_id = process_instance_id

    def resume_startup(self, context: StartupRecoveryContext) -> RecoveryResumeOutcome:
        return resume_incomplete_recovery(
            context,
            callbacks=self._callbacks,
            process_instance_id=self._process_instance_id,
        )


__all__ = [
    "ActivationPlanPair",
    "RecoveryOutcome",
    "RecoveryReadinessContext",
    "RecoveryReadinessProof",
    "RecoverySecurityCallbacks",
    "StagedSource",
    "SystemRecoveryService",
    "SystemRecoveryStartupStorage",
    "activation_binding_digest",
    "resume_incomplete_recovery",
]
