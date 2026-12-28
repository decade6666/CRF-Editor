"""C8 external installation anchor inspection and non-rewound generation fence.

The immutable marker lives beside (never inside) the business database root and
records installation/control UUIDs plus a monotonic fence counter. No mutable
control-file hash is stored. First initialization is allowed only for an
unambiguous fresh state; missing anchors/control or leftover recovery artifacts
always block before the legacy C7 initializer could recreate missing state.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import stat
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from src.config import AppConfig
from src.services import system_backup_storage as storage
from src.services.system_backup_control import ControlStore
from src.services.system_backup_errors import SystemBackupError
from src.services.system_recovery_control import (
    SystemRecoveryControl,
    current_process_instance_id,
    probe_control,
)
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_ANCHOR_INVALID,
    SYSTEM_RECOVERY_ARTIFACTS,
    SYSTEM_RECOVERY_BLOCKED,
    SYSTEM_RECOVERY_CONTROL_MISSING,
    SYSTEM_RECOVERY_COUNTER_MISMATCH,
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_NOT_INITIALIZED,
    SYSTEM_RECOVERY_PARTIAL_INIT,
    SYSTEM_RECOVERY_PATH_INVALID,
    SYSTEM_RECOVERY_PLAN_REQUIRED,
    SYSTEM_RECOVERY_SCAN_LIMIT,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_types import (
    AUDIT_ANCHORS_BOUND,
    BLOCKED_ACTIVE_MISSING,
    BLOCKED_ARTIFACTS,
    BLOCKED_COUNTER_MISMATCH,
    BLOCKED_INVALID_CONTROL,
    BLOCKED_INVALID_MARKER,
    BLOCKED_LOST_ANCHOR,
    BLOCKED_PARTIAL_INIT,
    BLOCKED_PATH,
    BLOCKED_SCAN,
    BLOCKED_UNKNOWN_ARTIFACT,
    FRESH,
    INITIALIZED,
    MAX_MARKER_BYTES,
    PARENT_SCAN_LIMIT,
    PENDING_MARKER_ADVANCED,
    PENDING_PREPARE_UNFENCED,
    GenerationSnapshot,
    InstallationInspection,
    InstallationMarker,
    canonical_bytes,
    is_hex_id,
)

MARKER_NAME = ".crf-recovery-installation.json"
MARKER_TEMP_PREFIX = MARKER_NAME + ".tmp-"
_MARKER_TEMP_RE = re.compile(r"^\.crf-recovery-installation\.json\.tmp-[0-9a-f]{32}$")
_ARTIFACT_KINDS = ("stage", "old", "protection")
_COMPANION_SUFFIX = ("-wal", "-shm", "-journal")


@dataclass(frozen=True)
class _ScanResult:
    marker_seen: bool
    artifact_count: int
    unknown_reserved: bool
    overflow: bool
    path_error: bool


def _absolute_path(value: str) -> Path:
    return Path(os.path.abspath(value))


def marker_path(config: AppConfig) -> Path:
    return _absolute_path(config.db_path).parent / MARKER_NAME


def _is_within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([str(path), str(root)]) == str(root)
    except ValueError:
        return False


def _paths_overlap(config: AppConfig) -> bool:
    db_path = _absolute_path(config.db_path)
    marker = marker_path(config)
    backup_root = _absolute_path(config.system_backup_root)
    upload_root = _absolute_path(config.upload_path)
    history_root = _absolute_path(config.design_history_path)
    switched_roots = (
        upload_root / "logos",
        upload_root / "organization-logos",
        history_root / "objects",
    )
    if db_path == marker:
        return True
    for path in (db_path, marker):
        if any(_is_within(path, root) for root in switched_roots):
            return True
        if _is_within(path, backup_root):
            return True
    return any(_is_within(backup_root, root) for root in switched_roots)


def _artifact_name_pattern(base: str, *, allow_companions: bool) -> re.Pattern[str]:
    kinds = "|".join(_ARTIFACT_KINDS)
    companion = r"(?:-(?:wal|shm|journal))?" if allow_companions else ""
    return re.compile(rf"^{re.escape(base)}\.crf-recovery-(?:{kinds})-[0-9a-f]{{32}}{companion}$")


def _scan_namespaces(config: AppConfig) -> _ScanResult:
    db_path = _absolute_path(config.db_path)
    # One scan per configured parent namespace; a parent can host more than one
    # recognized artifact base (for example logos + organization-logos).
    grouped: dict[Path, tuple[list[tuple[str, bool]], bool]] = {}
    for directory, base, allow_companions, is_db_parent in (
        (db_path.parent, db_path.name, True, True),
        (_absolute_path(config.upload_path), "logos", False, False),
        (_absolute_path(config.upload_path), "organization-logos", False, False),
        (_absolute_path(config.design_history_path), "objects", False, False),
    ):
        bases, marker_flags = grouped.setdefault(directory, ([], is_db_parent))
        bases.append((base, allow_companions))
        grouped[directory] = (bases, marker_flags or is_db_parent)
    marker_seen = False
    artifact_count = 0
    unknown = False
    overflow = False
    path_error = False
    for directory, (bases, is_db_parent) in grouped.items():
        try:
            info = os.lstat(directory)
        except FileNotFoundError:
            continue
        except OSError:
            path_error = True
            continue
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            path_error = True
            continue
        try:
            entries = os.listdir(directory)
        except OSError:
            path_error = True
            continue
        if len(entries) > PARENT_SCAN_LIMIT:
            overflow = True
            continue
        patterns = tuple(
            _artifact_name_pattern(base, allow_companions=allow_companions) for base, allow_companions in bases
        )
        for name in entries:
            if is_db_parent and name == MARKER_NAME:
                marker_seen = True
                continue
            if is_db_parent and _MARKER_TEMP_RE.match(name):
                artifact_count += 1
                continue
            if any(pattern.match(name) for pattern in patterns):
                artifact_count += 1
                continue
            if ".crf-recovery-" in name:
                unknown = True
    return _ScanResult(
        marker_seen=marker_seen,
        artifact_count=artifact_count,
        unknown_reserved=unknown,
        overflow=overflow,
        path_error=path_error,
    )


def _marker_invalid() -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_ANCHOR_INVALID, "恢复安装锚点不合法", 500)


def _parse_marker_bytes(raw: bytes) -> InstallationMarker:
    if len(raw) > MAX_MARKER_BYTES:
        raise _marker_invalid()
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _marker_invalid() from exc
    if not isinstance(value, dict):
        raise _marker_invalid()
    if set(value.keys()) != {"version", "installation_id", "control_id", "fence_counter"}:
        raise _marker_invalid()
    if type(value["version"]) is not int or value["version"] != 1:
        raise _marker_invalid()
    installation_id = value["installation_id"]
    control_id = value["control_id"]
    counter = value["fence_counter"]
    if not is_hex_id(installation_id, 32) or not is_hex_id(control_id, 32):
        raise _marker_invalid()
    if type(counter) is not int or not 0 <= counter <= (1 << 63) - 1:
        raise _marker_invalid()
    expected = canonical_bytes(
        {
            "version": 1,
            "installation_id": installation_id,
            "control_id": control_id,
            "fence_counter": counter,
        }
    )
    if raw != expected:
        raise _marker_invalid()
    return InstallationMarker(
        installation_id=installation_id,
        control_id=control_id,
        fence_counter=counter,
    )


def read_marker(config: AppConfig) -> InstallationMarker | None:
    """Read and validate the external anchor without modifying it."""
    marker = marker_path(config)
    parent = marker.parent
    if not os.path.lexists(parent):
        return None
    try:
        with storage._walk_trusted(parent, create=False) as dir_fd:
            try:
                info = os.stat(MARKER_NAME, dir_fd=dir_fd, follow_symlinks=False)
            except FileNotFoundError:
                return None
            except OSError as exc:
                raise _marker_invalid() from exc
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise _marker_invalid()
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
                raise _marker_invalid()
            if info.st_size > MAX_MARKER_BYTES:
                raise _marker_invalid()
            try:
                descriptor = os.open(MARKER_NAME, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
            except OSError as exc:
                raise _marker_invalid() from exc
            try:
                fstat = os.fstat(descriptor)
                if (
                    not stat.S_ISREG(fstat.st_mode)
                    or fstat.st_nlink != 1
                    or fstat.st_uid != os.geteuid()
                    or stat.S_IMODE(fstat.st_mode) != 0o600
                    or fstat.st_size > MAX_MARKER_BYTES
                ):
                    raise _marker_invalid()
                raw = os.read(descriptor, MAX_MARKER_BYTES + 1)
            finally:
                os.close(descriptor)
            return _parse_marker_bytes(raw)
    except SystemRecoveryError:
        raise
    except SystemBackupError as exc:
        raise _marker_invalid() from exc
    except OSError as exc:
        raise _marker_invalid() from exc


def _marker_payload(marker: InstallationMarker) -> bytes:
    return canonical_bytes(
        {
            "version": 1,
            "installation_id": marker.installation_id,
            "control_id": marker.control_id,
            "fence_counter": marker.fence_counter,
        }
    )


def _write_all(descriptor: int, payload: bytes) -> None:
    offset = 0
    while offset < len(payload):
        written = os.write(descriptor, payload[offset:])
        if written <= 0:
            raise OSError("short write")
        offset += written


def _write_marker(config: AppConfig, marker: InstallationMarker, *, replace: bool) -> None:
    """Atomically write or exclusively create the canonical fsynced anchor."""
    if not isinstance(marker, InstallationMarker):
        raise _marker_invalid()
    if not is_hex_id(marker.installation_id, 32) or not is_hex_id(marker.control_id, 32):
        raise _marker_invalid()
    if type(marker.fence_counter) is not int or marker.fence_counter < 0:
        raise _marker_invalid()
    payload = _marker_payload(marker)
    parent = marker_path(config).parent
    try:
        with storage._walk_trusted(parent, create=True) as dir_fd:
            if replace:
                temp_name = MARKER_TEMP_PREFIX + secrets.token_hex(16)
                temp_fd = os.open(
                    temp_name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=dir_fd,
                )
                try:
                    try:
                        _write_all(temp_fd, payload)
                        os.fchmod(temp_fd, 0o600)
                        os.fsync(temp_fd)
                    finally:
                        os.close(temp_fd)
                    os.replace(temp_name, MARKER_NAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                    os.fsync(dir_fd)
                except BaseException:
                    try:
                        os.unlink(temp_name, dir_fd=dir_fd)
                    except OSError:
                        pass
                    raise
            else:
                descriptor = os.open(
                    MARKER_NAME,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=dir_fd,
                )
                try:
                    try:
                        _write_all(descriptor, payload)
                        os.fchmod(descriptor, 0o600)
                        os.fsync(descriptor)
                    finally:
                        os.close(descriptor)
                    os.fsync(dir_fd)
                except BaseException:
                    try:
                        os.unlink(MARKER_NAME, dir_fd=dir_fd)
                    except OSError:
                        pass
                    raise
    except SystemRecoveryError:
        raise
    except (SystemBackupError, OSError, ValueError) as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "恢复控制存储不可用，请联系管理员", 500) from exc


def _verify_and_fsync_marker(config: AppConfig, expected: InstallationMarker) -> None:
    """Validate the marker identity and flush marker + directory before control commit."""
    if not isinstance(expected, InstallationMarker):
        raise _marker_invalid()
    parent = marker_path(config).parent
    try:
        with storage._walk_trusted(parent, create=False) as dir_fd:
            try:
                info = os.stat(MARKER_NAME, dir_fd=dir_fd, follow_symlinks=False)
            except OSError as exc:
                raise _marker_invalid() from exc
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise _marker_invalid()
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
                raise _marker_invalid()
            if info.st_size > MAX_MARKER_BYTES:
                raise _marker_invalid()
            try:
                descriptor = os.open(MARKER_NAME, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
            except OSError as exc:
                raise _marker_invalid() from exc
            try:
                raw = os.read(descriptor, MAX_MARKER_BYTES + 1)
                if _parse_marker_bytes(raw) != expected:
                    raise _marker_invalid()
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.fsync(dir_fd)
    except SystemRecoveryError:
        raise
    except SystemBackupError as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "恢复控制存储不可用，请联系管理员", 500) from exc
    except (OSError, ValueError) as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "恢复控制存储不可用，请联系管理员", 500) from exc


def _blocked_inspection(
    state: str,
    scan: _ScanResult,
    *,
    control_present: bool = False,
    c8_tables_present: bool = False,
    active_request_pending: bool = False,
    snapshot: GenerationSnapshot | None = None,
) -> InstallationInspection:
    return InstallationInspection(
        state=state,
        marker_present=scan.marker_seen,
        control_present=control_present,
        c8_tables_present=c8_tables_present,
        pending_fence=None,
        artifact_count=scan.artifact_count,
        active_request_pending=active_request_pending,
        active_db_present=False,
        snapshot=snapshot,
    )


def _inspect_anchors(
    config: AppConfig,
    scan: _ScanResult,
    marker: InstallationMarker | None,
    *,
    audit_bound_artifacts: bool = False,
) -> InstallationInspection:
    try:
        probe = probe_control(config)
    except SystemRecoveryError:
        if scan.marker_seen:
            return _blocked_inspection(BLOCKED_LOST_ANCHOR, scan)
        return _blocked_inspection(BLOCKED_INVALID_CONTROL, scan)
    active_db_present = _absolute_path(config.db_path).is_file()
    install = probe.install
    generation = probe.generation
    if install is not None:
        if install.state == "prepared":
            return _blocked_inspection(
                BLOCKED_PARTIAL_INIT,
                scan,
                control_present=probe.present,
                c8_tables_present=probe.c8_tables_present,
                active_request_pending=probe.active_request_pending,
            )
        if not scan.marker_seen or marker is None:
            return _blocked_inspection(
                BLOCKED_LOST_ANCHOR,
                scan,
                control_present=probe.present,
                c8_tables_present=probe.c8_tables_present,
            )
        if marker.installation_id != install.installation_id or marker.control_id != install.control_id:
            return _blocked_inspection(
                BLOCKED_LOST_ANCHOR,
                scan,
                control_present=probe.present,
                c8_tables_present=probe.c8_tables_present,
            )
        if generation is None:
            return _blocked_inspection(
                BLOCKED_INVALID_CONTROL,
                scan,
                control_present=probe.present,
                c8_tables_present=probe.c8_tables_present,
            )
        pending: str | None = None
        if marker.fence_counter == generation.active_counter:
            if generation.prepared_generation is not None:
                if generation.prepared_counter == marker.fence_counter + 1:
                    pending = PENDING_PREPARE_UNFENCED
                else:
                    return _blocked_inspection(
                        BLOCKED_COUNTER_MISMATCH,
                        scan,
                        control_present=probe.present,
                        c8_tables_present=probe.c8_tables_present,
                    )
        elif (
            generation.prepared_generation is not None
            and marker.fence_counter == generation.prepared_counter
            and marker.fence_counter == generation.active_counter + 1
        ):
            pending = PENDING_MARKER_ADVANCED
        else:
            return _blocked_inspection(
                BLOCKED_COUNTER_MISMATCH,
                scan,
                control_present=probe.present,
                c8_tables_present=probe.c8_tables_present,
            )
        if not active_db_present:
            return _blocked_inspection(
                BLOCKED_ACTIVE_MISSING,
                scan,
                control_present=probe.present,
                c8_tables_present=probe.c8_tables_present,
                active_request_pending=probe.active_request_pending,
            )
        if scan.artifact_count > 0:
            if not probe.active_request_pending:
                if audit_bound_artifacts and pending is None:
                    return InstallationInspection(
                        state=AUDIT_ANCHORS_BOUND,
                        marker_present=True,
                        control_present=True,
                        c8_tables_present=probe.c8_tables_present,
                        pending_fence=None,
                        artifact_count=scan.artifact_count,
                        active_request_pending=False,
                        active_db_present=True,
                        snapshot=GenerationSnapshot(
                            installation_id=install.installation_id,
                            control_id=install.control_id,
                            counter=generation.active_counter,
                            generation=generation.active_generation,
                        ),
                    )
                return _blocked_inspection(
                    BLOCKED_ARTIFACTS,
                    scan,
                    control_present=probe.present,
                    c8_tables_present=probe.c8_tables_present,
                )
        snapshot = GenerationSnapshot(
            installation_id=install.installation_id,
            control_id=install.control_id,
            counter=generation.active_counter,
            generation=generation.active_generation,
        )
        return InstallationInspection(
            state=INITIALIZED,
            marker_present=True,
            control_present=True,
            c8_tables_present=probe.c8_tables_present,
            pending_fence=pending,
            artifact_count=scan.artifact_count,
            active_request_pending=probe.active_request_pending,
            active_db_present=active_db_present,
            snapshot=snapshot,
        )
    if scan.marker_seen:
        return _blocked_inspection(
            BLOCKED_LOST_ANCHOR,
            scan,
            control_present=probe.present,
            c8_tables_present=probe.c8_tables_present,
        )
    if probe.c8_tables_present:
        return _blocked_inspection(
            BLOCKED_INVALID_CONTROL,
            scan,
            control_present=probe.present,
            c8_tables_present=True,
        )
    if scan.artifact_count > 0:
        return _blocked_inspection(
            BLOCKED_ARTIFACTS,
            scan,
            control_present=probe.present,
            c8_tables_present=probe.c8_tables_present,
        )
    if probe.present and not probe.c7_present:
        return _blocked_inspection(BLOCKED_INVALID_CONTROL, scan, control_present=True)
    return _blocked_inspection(
        FRESH,
        scan,
        control_present=probe.present,
        c8_tables_present=probe.c8_tables_present,
    )


def _inspect(config: AppConfig, *, audit_bound_artifacts: bool) -> InstallationInspection:
    if _paths_overlap(config):
        scan = _ScanResult(False, 0, False, False, False)
        return _blocked_inspection(BLOCKED_PATH, scan)
    scan = _scan_namespaces(config)
    if scan.path_error:
        return _blocked_inspection(BLOCKED_PATH, scan)
    if scan.overflow:
        return _blocked_inspection(BLOCKED_SCAN, scan)
    if scan.unknown_reserved:
        return _blocked_inspection(BLOCKED_UNKNOWN_ARTIFACT, scan)
    marker: InstallationMarker | None = None
    if scan.marker_seen:
        try:
            marker = read_marker(config)
        except SystemRecoveryError:
            return _blocked_inspection(BLOCKED_INVALID_MARKER, scan)
        if marker is None:
            return _blocked_inspection(BLOCKED_INVALID_MARKER, scan)
    return _inspect_anchors(config, scan, marker, audit_bound_artifacts=audit_bound_artifacts)


def inspect_installation(config: AppConfig) -> InstallationInspection:
    """Inspect anchors/control/artifacts read-only before any initialization."""
    return _inspect(config, audit_bound_artifacts=False)


def inspect_startup(config: AppConfig) -> InstallationInspection:
    """Startup inspection: accept recognised leftovers of finished requests read-only.

    Returns the ``inspect_installation`` result, except that ``BLOCKED_ARTIFACTS``
    becomes ``INITIALIZED`` with its snapshot and real artifact count when the
    leftovers rule holds and the anchor binding is unchanged after the check.
    """
    inspection = inspect_installation(config)
    if inspection.state != BLOCKED_ARTIFACTS:
        return inspection
    from src.services.system_recovery_retention import leftovers_recognised

    bound = inspect_anchor_binding(config)
    if (
        bound.state != AUDIT_ANCHORS_BOUND
        or bound.snapshot is None
        or not leftovers_recognised(config, bound.snapshot)
        or inspect_anchor_binding(config) != bound
    ):
        return inspection
    return replace(bound, state=INITIALIZED)


def inspect_anchor_binding(config: AppConfig) -> InstallationInspection:
    """Observe the anchor binding of an initialized installation with artifacts read-only.

    Point-in-time observation with no lock of its own: the caller holds the B
    lifecycle/maintenance lock and must re-check afterwards. ``AUDIT_ANCHORS_BOUND``
    implies marker counter == active counter, no pending fence and no prepared
    generation, marker/control ids bound, and the active DB present at inspection.
    It performs no request-phase, journal or artifact-provenance validation
    (terminal requests, including staged-then-aborted, also yield it); S2 must
    validate requests/journals/inventory and enforce Q4. It is never readiness or
    serving authority.
    """
    return _inspect(config, audit_bound_artifacts=True)


def _inspection_error(inspection: InstallationInspection) -> SystemRecoveryError:
    state = inspection.state
    if state == FRESH:
        return SystemRecoveryError(SYSTEM_RECOVERY_NOT_INITIALIZED, "系统恢复尚未初始化", 409)
    mapping = {
        BLOCKED_PARTIAL_INIT: (SYSTEM_RECOVERY_PARTIAL_INIT, "系统恢复首次初始化未完成，请联系管理员", 409),
        BLOCKED_LOST_ANCHOR: (SYSTEM_RECOVERY_CONTROL_MISSING, "系统恢复安装锚点或控制记录缺失", 409),
        BLOCKED_INVALID_MARKER: (SYSTEM_RECOVERY_ANCHOR_INVALID, "系统恢复安装锚点不合法", 409),
        BLOCKED_INVALID_CONTROL: (SYSTEM_RECOVERY_STORAGE_INVALID, "恢复控制存储状态不合法", 409),
        BLOCKED_COUNTER_MISMATCH: (SYSTEM_RECOVERY_COUNTER_MISMATCH, "系统恢复代际计数不一致", 409),
        BLOCKED_ARTIFACTS: (SYSTEM_RECOVERY_ARTIFACTS, "存在未闭环的恢复产物，不能继续", 409),
        BLOCKED_ACTIVE_MISSING: (SYSTEM_RECOVERY_ARTIFACTS, "当前业务数据库缺失且存在恢复产物", 409),
        BLOCKED_PATH: (SYSTEM_RECOVERY_PATH_INVALID, "恢复锚点路径与受管路径重叠或不安全", 409),
        BLOCKED_SCAN: (SYSTEM_RECOVERY_SCAN_LIMIT, "恢复目录扫描超出上限", 409),
        BLOCKED_UNKNOWN_ARTIFACT: (SYSTEM_RECOVERY_ARTIFACTS, "存在未知的恢复保留名称", 409),
    }
    code, detail, status = mapping.get(state, (SYSTEM_RECOVERY_BLOCKED, "系统恢复状态不安全，请联系管理员", 409))
    return SystemRecoveryError(code, detail, status)


def _run_legacy_initialize(config: AppConfig) -> None:
    store = ControlStore(config)
    try:
        store.initialize()
    finally:
        store.close()


class SystemRecoveryGenerationProvider:
    """Verified in-memory generation cache guarded by a process lifecycle lock."""

    def __init__(self, config: AppConfig, *, clock: Callable[[], datetime] | None = None) -> None:
        self._config = config
        self._clock = clock
        self._lock = threading.RLock()
        self._snapshot: GenerationSnapshot | None = None
        self._closed = False

    def _assert_open(self) -> None:
        if self._closed:
            raise SystemRecoveryError(SYSTEM_RECOVERY_NOT_INITIALIZED, "恢复代际提供器已关闭", 409)

    def close(self) -> None:
        with self._lock:
            self._snapshot = None
            self._closed = True

    def inspect(self) -> InstallationInspection:
        return inspect_installation(self._config)

    def invalidate(self) -> None:
        with self._lock:
            self._snapshot = None

    def snapshot(self) -> GenerationSnapshot:
        with self._lock:
            self._assert_open()
            if self._snapshot is None:
                raise SystemRecoveryError(SYSTEM_RECOVERY_NOT_INITIALIZED, "系统恢复代际尚未验证或已失效", 409)
            return self._snapshot

    def initialize(self) -> GenerationSnapshot:
        with self._lock:
            self._assert_open()
            inspection = inspect_installation(self._config)
            if inspection.state != FRESH:
                raise _inspection_error(inspection)
            try:
                _run_legacy_initialize(self._config)
            except SystemBackupError as exc:
                raise SystemRecoveryError(
                    SYSTEM_RECOVERY_STORAGE_INVALID, "恢复控制存储不可用，请联系管理员", 500
                ) from exc
            control = SystemRecoveryControl(self._config, clock=self._clock)
            try:
                install, generation = control.create_prepared_install()
                marker = InstallationMarker(
                    installation_id=install.installation_id,
                    control_id=install.control_id,
                    fence_counter=generation.active_counter,
                )
                _write_marker(self._config, marker, replace=False)
                committed = control.commit_install_initialized()
                self._snapshot = committed
                return committed
            except SystemRecoveryError:
                self._snapshot = None
                raise
            except (OSError, sqlite3.Error) as exc:
                self._snapshot = None
                raise SystemRecoveryError(
                    SYSTEM_RECOVERY_STORAGE_INVALID, "恢复控制存储不可用，请联系管理员", 500
                ) from exc
            finally:
                control.close()

    def load(self) -> GenerationSnapshot:
        with self._lock:
            self._assert_open()
            inspection = inspect_startup(self._config)
            if inspection.state != INITIALIZED or inspection.snapshot is None:
                self._snapshot = None
                raise _inspection_error(inspection)
            if inspection.pending_fence == PENDING_PREPARE_UNFENCED:
                control = SystemRecoveryControl(self._config, clock=self._clock)
                try:
                    resolved = control.abort_generation_fence()
                finally:
                    control.close()
            elif inspection.pending_fence == PENDING_MARKER_ADVANCED:
                control = SystemRecoveryControl(self._config, clock=self._clock)
                try:
                    install, generation_record = control.read_install_and_generation()
                    if generation_record.prepared_generation is None or generation_record.prepared_counter is None:
                        raise _marker_invalid()
                    expected = InstallationMarker(
                        installation_id=install.installation_id,
                        control_id=install.control_id,
                        fence_counter=generation_record.prepared_counter,
                    )
                    self._snapshot = None
                    _verify_and_fsync_marker(self._config, expected)
                    resolved = control.complete_generation_fence(
                        expected_counter=generation_record.prepared_counter,
                        expected_generation=generation_record.prepared_generation,
                    )
                except SystemRecoveryError:
                    self._snapshot = None
                    raise
                except (OSError, ValueError) as exc:
                    self._snapshot = None
                    raise SystemRecoveryError(
                        SYSTEM_RECOVERY_STORAGE_INVALID, "恢复控制存储不可用，请联系管理员", 500
                    ) from exc
                finally:
                    control.close()
            else:
                resolved = inspection.snapshot
            resolved_inspection = inspect_startup(self._config)
            if (
                resolved_inspection.state != INITIALIZED
                or resolved_inspection.pending_fence is not None
                or resolved_inspection.snapshot != resolved
            ):
                self._snapshot = None
                raise _inspection_error(resolved_inspection)
            self._snapshot = resolved
            return resolved

    def fence(self, *, request_id: str | None = None) -> GenerationSnapshot:
        with self._lock:
            self._assert_open()
            if self._snapshot is None:
                raise SystemRecoveryError(SYSTEM_RECOVERY_NOT_INITIALIZED, "系统恢复代际尚未验证或已失效", 409)
            if request_id is not None and not is_hex_id(request_id, 32):
                raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复请求标识不合法", 400)
            inspection = inspect_installation(self._config)
            if inspection.state != INITIALIZED or inspection.pending_fence is not None:
                self._snapshot = None
                raise _inspection_error(inspection)
            if inspection.snapshot != self._snapshot:
                self._snapshot = None
                raise SystemRecoveryError(SYSTEM_RECOVERY_GENERATION_MISMATCH, "系统恢复代际已变化，请重新验证", 409)
            current = self._snapshot
            control = SystemRecoveryControl(self._config, clock=self._clock)
            try:
                try:
                    prepared = control.prepare_generation_fence(request_id=request_id)
                except SystemRecoveryError as exc:
                    if exc.code != SYSTEM_RECOVERY_PLAN_REQUIRED:
                        self._snapshot = None
                    raise
                try:
                    marker = InstallationMarker(
                        installation_id=current.installation_id,
                        control_id=current.control_id,
                        fence_counter=prepared.counter,
                    )
                    _write_marker(self._config, marker, replace=True)
                    committed = control.complete_generation_fence(
                        expected_counter=prepared.counter,
                        expected_generation=prepared.generation,
                    )
                except BaseException:
                    self._snapshot = None
                    raise
                self._snapshot = committed
                return committed
            finally:
                control.close()


__all__ = [
    "MARKER_NAME",
    "SystemRecoveryGenerationProvider",
    "current_process_instance_id",
    "inspect_anchor_binding",
    "inspect_installation",
    "inspect_startup",
    "marker_path",
    "read_marker",
]
