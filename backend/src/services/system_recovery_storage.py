"""C8 recovery storage layout, fixed map, space/H2 admission and durable primitives.

Only configured namespace roots are represented. Physical operations use no-follow
regular single-link files, trusted owners and explicit sibling artifact names that
the C8 anchor scanner recognizes.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from src.config import AppConfig
from src.services import system_backup_storage as backup_storage
from src.services import system_recovery_bootstrap as bootstrap_module
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import MAX_FILES
from src.services.system_recovery_bootstrap import BootstrapRefused, validate_trusted_paths
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_RETAINED_LIMIT,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SYSTEM_RECOVERY_UNSUPPORTED,
    SystemRecoveryError,
)
from src.services.system_recovery_types import (
    MAX_STORED_PAIRS,
    is_hex_id,
)

MIN_FREE_BYTES = 1 << 30
# Kept free next to a temporary database copy in the backup root.
SCRATCH_MARGIN_BYTES = 64 * 1024 * 1024
MAX_STATES = 100000
MAX_PLAN_BYTES = 16 * 1024 * 1024
MAX_PREVIOUS_NAMESPACE_BYTES = 16 * 1024 * 1024 * 1024
MAX_PREVIOUS_NAMESPACE_FILES = 100000
ARTIFACT_KINDS = ("stage", "old", "protection")
PHASE_SECONDS = {
    "preflight": 600.0,
    "drain": 180.0,
    "protection": 600.0,
    "stage": 600.0,
    "switch": 60.0,
    "verify": 300.0,
    "overall": 1800.0,
    "rollback": 600.0,
}
_COMPANIONS = ("-wal", "-shm", "-journal")
_CHUNK = 1024 * 1024
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)


def _storage_error(detail: str = "恢复存储不可安全使用，请联系管理员") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, detail, 500)


def _integrity_error(detail: str = "恢复文件校验失败") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 422)


def _cancelled(detail: str = "恢复操作已取消或超时") -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 409)


@dataclass(frozen=True)
class WorkGuard:
    """Absolute monotonic deadline plus cooperative stop check for bounded work."""

    deadline: float | None = None
    stop: Callable[[], bool] | None = None
    clock: Callable[[], float] = time.monotonic

    def check(self) -> None:
        if self.stop is not None and self.stop():
            raise _cancelled("恢复操作已取消")
        if self.deadline is not None and self.clock() > self.deadline:
            raise _cancelled("恢复操作已超时")

    def remaining(self) -> float | None:
        if self.deadline is None:
            return None
        return max(self.deadline - self.clock(), 0.0)


def phase_guard(
    phase: str,
    *,
    overall_deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> WorkGuard:
    """Build a bounded phase guard using the real monotonic clock by default."""
    if phase not in PHASE_SECONDS:
        raise _storage_error("恢复阶段时限类别不合法")
    active_clock = clock or time.monotonic
    deadline = active_clock() + PHASE_SECONDS[phase]
    if overall_deadline is not None:
        deadline = min(deadline, overall_deadline)
    return WorkGuard(deadline=deadline, stop=stop, clock=active_clock)


def _guard_from(
    *,
    deadline: float | None,
    stop: Callable[[], bool] | None,
    clock: Callable[[], float] | None,
    phase: str | None = None,
) -> WorkGuard:
    active_clock = clock or time.monotonic
    if deadline is None and phase is not None:
        deadline = active_clock() + PHASE_SECONDS[phase]
    return WorkGuard(deadline=deadline, stop=stop, clock=active_clock)


def _absolute(value: str | Path) -> Path:
    return Path(os.path.abspath(str(value)))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_all(descriptor: int, payload: bytes) -> None:
    offset = 0
    while offset < len(payload):
        written = os.write(descriptor, payload[offset:])
        if written <= 0:
            raise OSError("short write")
        offset += written


def fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(str(path), os.O_RDONLY | _O_DIRECTORY)
    except OSError as exc:
        raise _storage_error("无法同步恢复目录") from exc
    try:
        os.fsync(descriptor)
    except OSError as exc:
        raise _storage_error("无法同步恢复目录") from exc
    finally:
        os.close(descriptor)


@dataclass(frozen=True)
class NamespaceSpec:
    name: str
    active: Path
    parent: Path
    base: str
    allow_companions: bool
    resource_kind: str
    device: int

    def artifact_name(self, kind: str, artifact_id: str, companion: str | None = None) -> str:
        return artifact_name(self, kind, artifact_id, companion=companion)

    def artifact_path(self, kind: str, artifact_id: str, companion: str | None = None) -> Path:
        return self.parent / self.artifact_name(kind, artifact_id, companion=companion)


@dataclass(frozen=True)
class RecoveryLayout:
    namespaces: tuple[NamespaceSpec, ...]
    db: NamespaceSpec

    def spec(self, name: str) -> NamespaceSpec:
        for item in self.namespaces:
            if item.name == name:
                return item
        raise KeyError(name)


def artifact_name(spec: NamespaceSpec, kind: str, artifact_id: str, *, companion: str | None = None) -> str:
    if not isinstance(spec, NamespaceSpec):
        raise _storage_error("恢复命名空间不合法")
    if kind not in ARTIFACT_KINDS or not is_hex_id(artifact_id, 32):
        raise _storage_error("恢复产物标识不合法")
    if companion is not None:
        if not spec.allow_companions or companion not in _COMPANIONS:
            raise _storage_error("恢复数据库伴随文件不合法")
    return f"{spec.base}.crf-recovery-{kind}-{artifact_id}{companion or ''}"


def _trusted_report(config: AppConfig):
    try:
        report = validate_trusted_paths(config)
    except BootstrapRefused as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_UNSUPPORTED, "恢复路径不安全或文件系统不受支持", 409) from exc
    if not report.supported_filesystems:
        raise SystemRecoveryError(SYSTEM_RECOVERY_UNSUPPORTED, "恢复路径文件系统不受支持", 409)
    devices = {item.namespace: int(item.device) for item in report.namespaces}
    return devices


def _mount_point_for(path: Path) -> str | None:
    """Return the deepest mount point covering ``path`` (best-effort, read-only)."""
    try:
        records = bootstrap_module._read_mountinfo()
    except Exception:
        return None
    if records is None:
        return None
    target = os.path.normpath(os.path.abspath(str(path)))
    best = None
    for record in records:
        point = os.path.normpath(record.mount_point)
        if point == target or point == "/" or target.startswith(point.rstrip("/") + "/"):
            if best is None or len(point) > len(best):
                best = point
    return best


def _existing_device(path: Path) -> int:
    current = _absolute(path)
    while True:
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            if current.parent == current:
                raise _storage_error("恢复命名空间设备不可确认")
            current = current.parent
            continue
        except OSError as exc:
            raise _storage_error("恢复命名空间不可访问") from exc
        if stat.S_ISLNK(info.st_mode):
            raise _storage_error("恢复命名空间不能是链接")
        return int(info.st_dev)


def _validate_namespace_device(active: Path, parent: Path, reported: int, *, is_directory: bool) -> int:
    """Require active/parent/sibling-artifact paths on one renameable physical device."""
    active_info = None
    try:
        active_info = os.lstat(active)
    except FileNotFoundError:
        active_info = None
    except OSError as exc:
        raise _storage_error("恢复命名空间不可访问") from exc
    parent_info = None
    try:
        parent_info = os.lstat(parent)
    except FileNotFoundError:
        parent_info = None
    except OSError as exc:
        raise _storage_error("恢复命名空间不可访问") from exc
    for info in (active_info, parent_info):
        if info is not None and stat.S_ISLNK(info.st_mode):
            raise _storage_error("恢复命名空间不能是链接")
    if parent_info is not None and not stat.S_ISDIR(parent_info.st_mode):
        raise _storage_error("恢复命名空间父目录不合法")
    if active_info is not None:
        if is_directory and not stat.S_ISDIR(active_info.st_mode):
            raise _storage_error("恢复命名空间不是目录")
        if not is_directory and not stat.S_ISREG(active_info.st_mode):
            raise _storage_error("恢复数据库路径不合法")
        if active_info.st_nlink != 1 and not is_directory:
            raise _storage_error("恢复数据库文件链接不合法")
    parent_device = int(parent_info.st_dev) if parent_info is not None else _existing_device(parent)
    active_device = int(active_info.st_dev) if active_info is not None else parent_device
    if active_device != parent_device:
        raise _storage_error("恢复命名空间与其父目录不在同一物理设备")
    if reported != parent_device:
        raise _storage_error("恢复命名空间设备与信任报告不一致")
    if is_directory and active_info is not None:
        active_mount = _mount_point_for(active)
        parent_mount = _mount_point_for(parent)
        if active_mount is not None and active_mount != parent_mount:
            raise _storage_error("恢复命名空间挂载点不可安全重命名")
    return parent_device


def build_layout(config: AppConfig) -> RecoveryLayout:
    """Validate fixed namespaces and return sibling artifact paths (no writes)."""
    devices = _trusted_report(config)
    db_path = _absolute(config.db_path)
    upload = _absolute(config.upload_path)
    history = _absolute(config.design_history_path)
    raw = (
        ("database", db_path, db_path.parent, db_path.name, True, "database", "database", False),
        ("logos", upload / "logos", upload, "logos", False, "logos", "logos", True),
        (
            "organization_logos",
            upload / "organization-logos",
            upload,
            "organization-logos",
            False,
            "organization_logos",
            "organization_logos",
            True,
        ),
        (
            "history_objects",
            history / "objects",
            history,
            "objects",
            False,
            "history_objects",
            "design_history_objects",
            True,
        ),
    )
    specs: list[NamespaceSpec] = []
    for name, active, parent, base, companions, kind, device_name, is_directory in raw:
        reported = devices.get(device_name)
        if reported is None:
            raise _storage_error("恢复设备信息缺失")
        device = _validate_namespace_device(active, parent, reported, is_directory=is_directory)
        specs.append(
            NamespaceSpec(
                name=name,
                active=active,
                parent=parent,
                base=base,
                allow_companions=companions,
                resource_kind=kind,
                device=device,
            )
        )
    db_spec = specs[0]
    return RecoveryLayout(namespaces=tuple(specs), db=db_spec)


# --- H2 accounting / admission -------------------------------------------


@dataclass(frozen=True)
class H2BudgetState:
    valid: bool
    configured: bool = False
    scheduled_limit: int | None = None
    protection_limit: int | None = None
    scheduled_stored_bytes: int = 0
    protection_stored_bytes: int = 0
    scheduled_snapshot_count: int = 0
    protection_snapshot_count: int = 0

    @property
    def paused_unconfigured(self) -> bool:
        return self.valid and not self.configured


@dataclass(frozen=True)
class H2ReserveDecision:
    reserve_bytes: int
    paused_unconfigured: bool


def _validate_h2_side(state: H2BudgetState, label: str) -> None:
    if not isinstance(state, H2BudgetState):
        raise _integrity_error("H2 安全预算状态不合法")
    if not state.valid:
        raise SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, "H2 安全预算损坏，拒绝恢复", 409)
    if (
        type(state.scheduled_stored_bytes) is not int
        or type(state.protection_stored_bytes) is not int
        or state.scheduled_stored_bytes < 0
        or state.protection_stored_bytes < 0
    ):
        raise SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, "H2 安全预算用量不合法", 409)
    if not state.configured:
        if state.scheduled_limit is not None or state.protection_limit is not None:
            raise SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, "H2 安全预算状态不一致", 409)
        return
    if state.protection_limit is None or state.scheduled_limit is None:
        raise SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, "H2 安全预算状态不一致", 409)
    if (
        type(state.scheduled_limit) is not int
        or type(state.protection_limit) is not int
        or state.scheduled_limit <= 0
        or state.protection_limit <= 0
        or state.scheduled_limit > (1 << 63) - 1
        or state.protection_limit > (1 << 63) - 1
    ):
        raise SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, "H2 安全预算状态不合法", 409)


def h2_admission_reserve(current: H2BudgetState, target: H2BudgetState) -> H2ReserveDecision:
    """Reserve each defined side's unused protection capacity; NULL sides contribute 0.

    A valid unconfigured (NULL) side is paused and contributes zero reserve for that
    side only; the other defined side's unused protection reserve is retained and the
    final value is the maximum of the defined sides.
    """
    _validate_h2_side(current, "current")
    _validate_h2_side(target, "target")
    paused = (not current.configured) or (not target.configured)
    unused: list[int] = []
    for state in (current, target):
        if state.configured:
            assert state.protection_limit is not None
            unused.append(max(state.protection_limit - state.protection_stored_bytes, 0))
    return H2ReserveDecision(reserve_bytes=max(unused) if unused else 0, paused_unconfigured=paused)


@dataclass(frozen=True)
class DeviceNeed:
    device: int
    additional_bytes: int


@dataclass(frozen=True)
class DeviceAdmission:
    device: int
    additional_bytes: int
    reserve_bytes: int
    required_free: int


@dataclass(frozen=True)
class SpaceAdmission:
    per_device: dict[int, DeviceAdmission]
    retained_pairs: int


def evaluate_space_admission(
    *,
    needs: dict[str, DeviceNeed],
    free_bytes: dict[int, int],
    reserves: dict[int, int],
    retained_pairs: int,
    overhead_bytes: int = 0,
    shortage_detail: Callable[[int, int, int], str] | None = None,
) -> SpaceAdmission:
    if type(retained_pairs) is not int or retained_pairs < 0:
        raise _storage_error("保留恢复代际数量不合法")
    if retained_pairs >= MAX_STORED_PAIRS:
        raise SystemRecoveryError(
            SYSTEM_RECOVERY_RETAINED_LIMIT,
            "保留的恢复代际数量已达上限，不会自动清理",
            507,
        )
    grouped: dict[int, int] = {}
    for name, need in needs.items():
        if not isinstance(need, DeviceNeed):
            raise _storage_error("空间需求信息不合法")
        if type(need.device) is not int or type(need.additional_bytes) is not int or need.additional_bytes < 0:
            raise _storage_error("空间需求信息不合法")
        grouped[need.device] = grouped.get(need.device, 0) + need.additional_bytes
    if type(overhead_bytes) is not int or overhead_bytes < 0:
        raise _storage_error("空间开销参数不合法")
    result: dict[int, DeviceAdmission] = {}
    for device, additional in grouped.items():
        reserve = reserves.get(device, 0)
        if type(reserve) is not int or reserve < 0:
            raise _storage_error("空间预留参数不合法")
        free = free_bytes.get(device)
        if type(free) is not int or free < 0:
            raise _storage_error("磁盘可用空间不可确认，拒绝恢复")
        required = MIN_FREE_BYTES + reserve + additional + overhead_bytes
        if free < required:
            detail = shortage_detail(device, free, required) if shortage_detail else "磁盘可用空间不足，拒绝恢复"
            raise _storage_error(detail)
        result[device] = DeviceAdmission(
            device=device,
            additional_bytes=additional,
            reserve_bytes=reserve,
            required_free=required,
        )
    return SpaceAdmission(per_device=result, retained_pairs=retained_pairs)


# --- verified files / trees ------------------------------------------------


@dataclass(frozen=True)
class TreeFile:
    relative_path: str
    byte_count: int
    sha256: str


@dataclass(frozen=True)
class TreeInventory:
    files: tuple[TreeFile, ...]
    total_bytes: int

    @property
    def digest(self) -> str:
        payload = [{"path": item.relative_path, "bytes": item.byte_count, "sha256": item.sha256} for item in self.files]
        return _sha(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))


def _open_regular_nofollow(path: Path) -> tuple[int, os.stat_result]:
    flags = os.O_RDONLY | _NOFOLLOW | _O_BINARY
    try:
        descriptor = os.open(str(path), flags)
    except OSError as exc:
        raise _integrity_error("恢复文件不可读取") from exc
    try:
        info = os.fstat(descriptor)
    except OSError as exc:
        os.close(descriptor)
        raise _integrity_error("恢复文件不可读取") from exc
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(descriptor)
        raise _integrity_error("恢复文件不是受信任的普通文件")
    return descriptor, info


def hash_file_verified(
    path: Path,
    *,
    expected_bytes: int,
    expected_sha256: str,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> str:
    """Stream-hash one regular file with bounded chunks and cooperative guards."""
    if type(expected_bytes) is not int or expected_bytes < 0 or not isinstance(expected_sha256, str):
        raise _integrity_error()
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    descriptor, before = _open_regular_nofollow(Path(path))
    try:
        if before.st_size != expected_bytes:
            raise _integrity_error()
        digest = hashlib.sha256()
        total = 0
        while True:
            guard.check()
            chunk = os.read(descriptor, _CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > expected_bytes:
                raise _integrity_error()
            digest.update(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    if (
        total != expected_bytes
        or digest.hexdigest() != expected_sha256
        or (before.st_dev, before.st_ino, before.st_size) != (after.st_dev, after.st_ino, after.st_size)
    ):
        raise _integrity_error()
    return digest.hexdigest()


def hash_file_stream(
    path: Path,
    *,
    max_bytes: int,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> tuple[str, int]:
    """Stream-hash one regular file of unknown expected size within a hard cap."""
    if type(max_bytes) is not int or max_bytes < 0:
        raise _integrity_error()
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    descriptor, before = _open_regular_nofollow(Path(path))
    try:
        if before.st_size < 0 or before.st_size > max_bytes:
            raise _integrity_error("恢复文件超出大小上限")
        digest = hashlib.sha256()
        total = 0
        while True:
            guard.check()
            chunk = os.read(descriptor, _CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise _integrity_error("恢复文件超出大小上限")
            digest.update(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    if total != before.st_size or (before.st_dev, before.st_ino, before.st_size) != (
        after.st_dev,
        after.st_ino,
        after.st_size,
    ):
        raise _integrity_error()
    return digest.hexdigest(), total


def read_file_verified(
    path: Path,
    *,
    expected_bytes: int,
    expected_sha256: str,
    max_bytes: int | None = None,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> bytes:
    """Bounded whole-read only for small metadata/evidence files (never databases)."""
    if type(expected_bytes) is not int or expected_bytes < 0:
        raise _integrity_error()
    if max_bytes is not None and expected_bytes > max_bytes:
        raise _integrity_error("恢复文件超出大小上限")
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    descriptor, before = _open_regular_nofollow(Path(path))
    try:
        if before.st_size != expected_bytes:
            raise _integrity_error()
        chunks: list[bytes] = []
        total = 0
        while True:
            guard.check()
            chunk = os.read(descriptor, _CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > expected_bytes or (max_bytes is not None and total > max_bytes):
                raise _integrity_error()
            chunks.append(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    data = b"".join(chunks)
    if (
        len(data) != expected_bytes
        or _sha(data) != expected_sha256
        or (before.st_dev, before.st_ino, before.st_size) != (after.st_dev, after.st_ino, after.st_size)
    ):
        raise _integrity_error()
    return data


def copy_file_verified(
    source: Path,
    destination: Path,
    *,
    expected_sha256: str,
    expected_bytes: int,
    max_bytes: int | None = None,
    deadline: float | None = None,
    clock: Callable[[], float] | None = None,
    stop: Callable[[], bool] | None = None,
) -> str:
    """Copy one regular file exclusively, fsync, verify size/hash; remove partial on error."""
    if type(expected_bytes) is not int or expected_bytes < 0:
        raise _integrity_error()
    if max_bytes is not None and expected_bytes > max_bytes:
        raise _integrity_error("恢复文件超出大小上限")
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    guard.check()
    source = Path(source)
    destination = Path(destination)
    descriptor, before = _open_regular_nofollow(source)
    if before.st_size != expected_bytes:
        os.close(descriptor)
        raise _integrity_error("恢复文件大小不一致")
    parent = destination.parent
    try:
        parent_info = os.stat(parent, follow_symlinks=False)
    except OSError as exc:
        os.close(descriptor)
        raise _storage_error("恢复目标目录不可访问") from exc
    if not stat.S_ISDIR(parent_info.st_mode) or stat.S_ISLNK(parent_info.st_mode):
        os.close(descriptor)
        raise _storage_error("恢复目标目录不合法")
    out_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _O_BINARY
    try:
        out_fd = os.open(str(parent / destination.name), out_flags, 0o600)
    except FileExistsError:
        os.close(descriptor)
        raise _storage_error("恢复目标已存在，拒绝覆盖")
    except OSError as exc:
        os.close(descriptor)
        raise _storage_error("无法创建恢复目标文件") from exc
    digest = hashlib.sha256()
    total = 0
    try:
        while True:
            guard.check()
            chunk = os.read(descriptor, _CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > expected_bytes or (max_bytes is not None and total > max_bytes):
                raise _integrity_error("恢复文件超出大小上限")
            digest.update(chunk)
            try:
                _write_all(out_fd, chunk)
            except OSError as exc:
                raise _storage_error("写入恢复文件失败") from exc
        os.fsync(out_fd)
        after = os.fstat(descriptor)
    except BaseException as exc:
        try:
            os.close(out_fd)
        except OSError:
            pass
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            os.unlink(str(parent / destination.name))
            fsync_directory(parent)
        except Exception:
            pass
        if isinstance(exc, SystemRecoveryError):
            raise
        if isinstance(exc, OSError):
            raise _storage_error("复制恢复文件失败") from exc
        raise
    os.close(out_fd)
    os.close(descriptor)
    if (
        total != expected_bytes
        or digest.hexdigest() != expected_sha256
        or (before.st_dev, before.st_ino, before.st_size) != (after.st_dev, after.st_ino, after.st_size)
    ):
        try:
            os.unlink(str(parent / destination.name))
            fsync_directory(parent)
        except Exception:
            pass
        raise _integrity_error("恢复文件复制校验失败")
    fsync_directory(parent)
    return digest.hexdigest()


def rename_durable(
    source: Path,
    target: Path,
    *,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> None:
    """Rename one resource exclusively and fsync both parent directories."""
    source = Path(source)
    target = Path(target)
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    guard.check()
    try:
        os.lstat(target)
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise _storage_error("恢复目标不可访问") from exc
    else:
        raise _storage_error("恢复目标已存在，拒绝覆盖")
    try:
        os.rename(source, target)
    except OSError:
        raise
    try:
        fsync_directory(source.parent)
        if target.parent != source.parent:
            fsync_directory(target.parent)
    except SystemRecoveryError:
        raise


def path_identity(path: Path) -> str:
    """Stable identity of one resource entry used by switch intents."""
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise _storage_error("恢复资源身份不可确认") from exc
    if stat.S_ISLNK(info.st_mode):
        raise _storage_error("恢复资源不能是链接")
    payload = {
        "dev": int(info.st_dev),
        "ino": int(info.st_ino),
        "mode": int(info.st_mode),
        "size": int(info.st_size),
        "mtime_ns": int(info.st_mtime_ns),
    }
    return _sha(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))


def _regular_file_entries(directory: Path, guard: WorkGuard | None = None) -> list[Path]:
    base = Path(directory)
    active = guard or WorkGuard()
    try:
        info = os.lstat(base)
    except OSError as exc:
        raise _integrity_error("恢复目录不可访问") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise _integrity_error("恢复目录不合法")
    entries: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False, onerror=_walk_error):
        active.check()
        current = Path(dirpath)
        for name in dirnames:
            child = current / name
            try:
                child_info = os.lstat(child)
            except OSError as exc:
                raise _integrity_error("恢复目录不可访问") from exc
            if stat.S_ISLNK(child_info.st_mode) or not stat.S_ISDIR(child_info.st_mode):
                raise _integrity_error("恢复目录包含链接或非目录")
        for name in filenames:
            child = current / name
            try:
                child_info = os.lstat(child)
            except OSError as exc:
                raise _integrity_error("恢复目录不可访问") from exc
            if stat.S_ISLNK(child_info.st_mode) or not stat.S_ISREG(child_info.st_mode) or child_info.st_nlink != 1:
                raise _integrity_error("恢复目录包含链接或非普通文件")
            entries.append(child)
        if len(entries) > MAX_FILES:
            raise _integrity_error("恢复文件数量超出上限")
    entries.sort(key=lambda item: item.relative_to(base).as_posix())
    return entries


def _walk_error(_error: OSError) -> None:
    raise _integrity_error("恢复目录扫描失败")


def scan_tree(
    directory: Path,
    *,
    max_files: int = MAX_FILES,
    max_bytes: int = MAX_PREVIOUS_NAMESPACE_BYTES,
    deadline: float | None = None,
    stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
) -> TreeInventory:
    guard = _guard_from(deadline=deadline, stop=stop, clock=clock)
    base = Path(directory)
    files: list[TreeFile] = []
    total = 0
    for child in _regular_file_entries(base, guard):
        guard.check()
        relative = child.relative_to(base).as_posix()
        descriptor, info = _open_regular_nofollow(child)
        try:
            digest = hashlib.sha256()
            count = 0
            while True:
                guard.check()
                chunk = os.read(descriptor, _CHUNK)
                if not chunk:
                    break
                count += len(chunk)
                if count > max_bytes:
                    raise _integrity_error("恢复目录超出大小上限")
                digest.update(chunk)
        finally:
            os.close(descriptor)
        total += count
        if total > max_bytes or len(files) >= max_files:
            raise _integrity_error("恢复目录超出上限")
        files.append(TreeFile(relative_path=relative, byte_count=count, sha256=digest.hexdigest()))
    return TreeInventory(files=tuple(files), total_bytes=total)


def ensure_private_dir(path: Path) -> Path:
    """Create/validate one private recovery sidecar directory without following links."""
    target = _absolute(path)
    try:
        with backup_storage._walk_trusted(target, create=True, final_mode=0o700):
            pass
    except SystemBackupError as exc:
        raise _storage_error("恢复辅助目录不可安全使用") from exc
    return target


def recovery_root(config: AppConfig) -> Path:
    return _absolute(config.system_backup_root) / "recovery"


def sidecar_directory(config: AppConfig, category: str) -> Path:
    if category not in {"plans", "protection", "receipts", "scratch"}:
        raise _storage_error("恢复辅助目录类别不合法")
    return ensure_private_dir(recovery_root(config) / category)


def read_private_bytes(path: Path, *, max_bytes: int) -> bytes:
    try:
        return backup_storage.read_file_bounded(Path(path), max_bytes=max_bytes)
    except SystemBackupError as exc:
        raise _integrity_error("恢复辅助文件不可读取或校验失败") from exc


def write_immutable_file(path: Path, payload: bytes, *, scratch: Path | None = None) -> None:
    """Exclusively create a private bounded file, fsync file and parent directory.

    With ``scratch``, write and sync a uniquely named file there first and then
    rename it to the final name. On failure no temporary or newly created final
    file remains, and an existing final file is never touched.
    """
    if not isinstance(payload, (bytes, bytearray)):
        raise _storage_error()
    target = _absolute(path)
    parent = target.parent
    ensure_private_dir(parent)
    if scratch is not None:
        if os.path.lexists(target):
            raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "恢复证据文件已存在，拒绝覆盖", 409)
        staged = _absolute(scratch) / f"sidecar-{secrets.token_hex(16)}"
        write_immutable_file(staged, payload)
        try:
            rename_durable(staged, target)
        except BaseException as exc:
            try:
                if os.path.lexists(staged):
                    os.unlink(staged)
                elif os.path.lexists(target):
                    os.unlink(target)
            except OSError:
                pass
            if isinstance(exc, OSError):
                raise _storage_error("写入恢复辅助文件失败") from exc
            raise
        return
    try:
        with backup_storage._walk_trusted(parent, create=False) as dir_fd:
            descriptor = os.open(
                target.name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _O_BINARY,
                0o600,
                dir_fd=dir_fd,
            )
            try:
                try:
                    _write_all(descriptor, bytes(payload))
                    os.fchmod(descriptor, 0o600)
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                os.fsync(dir_fd)
            except BaseException:
                try:
                    os.unlink(target.name, dir_fd=dir_fd)
                except OSError:
                    pass
                raise
    except FileExistsError as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "恢复证据文件已存在，拒绝覆盖", 409) from exc
    except SystemRecoveryError:
        raise
    except SystemBackupError as exc:
        raise _storage_error("恢复辅助文件不可安全写入") from exc
    except OSError as exc:
        raise _storage_error("写入恢复辅助文件失败") from exc


def write_atomic_file(path: Path, payload: bytes) -> None:
    """Atomically replace one sidecar through temp+fsync+rename (for receipts only)."""
    target = _absolute(path)
    parent = target.parent
    ensure_private_dir(parent)
    temp_name = f".{target.name}.tmp-{os.getpid()}-{os.urandom(8).hex()}"
    try:
        with backup_storage._walk_trusted(parent, create=False) as dir_fd:
            descriptor = os.open(
                temp_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _O_BINARY,
                0o600,
                dir_fd=dir_fd,
            )
            try:
                try:
                    _write_all(descriptor, bytes(payload))
                    os.fchmod(descriptor, 0o600)
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                os.replace(temp_name, target.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                os.fsync(dir_fd)
            except BaseException:
                try:
                    os.unlink(temp_name, dir_fd=dir_fd)
                except OSError:
                    pass
                raise
    except SystemRecoveryError:
        raise
    except SystemBackupError as exc:
        raise _storage_error("恢复辅助文件不可安全写入") from exc
    except OSError as exc:
        raise _storage_error("写入恢复辅助文件失败") from exc


def directory_free_bytes(path: Path) -> int:
    try:
        return int(shutil.disk_usage(str(path)).free)
    except OSError as exc:
        raise _storage_error("无法读取磁盘可用空间") from exc


def scratch_free_bytes(config: AppConfig) -> int:
    """Free space for temporary copies on the backup volume; creates nothing."""
    path = recovery_root(config) / "scratch"
    while not path.exists():
        path = path.parent
    return directory_free_bytes(path)


def scratch_device(config: AppConfig) -> int:
    """Device holding the backup volume's scratch directory; creates nothing."""
    path = recovery_root(config) / "scratch"
    while not path.exists():
        path = path.parent
    try:
        return int(os.stat(path).st_dev)
    except OSError as exc:
        raise _storage_error("无法读取磁盘可用空间") from exc


def bounded_overhead_bytes(counts: Iterable[int]) -> int:
    total = 0
    for item in counts:
        total += max(int(item), 0)
    return total


__all__ = [
    "ARTIFACT_KINDS",
    "DeviceAdmission",
    "DeviceNeed",
    "H2BudgetState",
    "H2ReserveDecision",
    "MAX_PLAN_BYTES",
    "MAX_STATES",
    "MIN_FREE_BYTES",
    "SCRATCH_MARGIN_BYTES",
    "NamespaceSpec",
    "PHASE_SECONDS",
    "RecoveryLayout",
    "SpaceAdmission",
    "TreeFile",
    "TreeInventory",
    "WorkGuard",
    "artifact_name",
    "build_layout",
    "copy_file_verified",
    "directory_free_bytes",
    "ensure_private_dir",
    "evaluate_space_admission",
    "fsync_directory",
    "h2_admission_reserve",
    "hash_file_stream",
    "hash_file_verified",
    "path_identity",
    "phase_guard",
    "read_file_verified",
    "read_private_bytes",
    "recovery_root",
    "rename_durable",
    "scan_tree",
    "scratch_device",
    "scratch_free_bytes",
    "sidecar_directory",
    "write_atomic_file",
    "write_immutable_file",
]
