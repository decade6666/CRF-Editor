"""Fail-closed C8 process bootstrap: OS lock, trusted paths and startup recovery gate.

This module owns the single-process lifecycle lock and the decision to start
ordinary business work, start a minimal blocked maintenance shell, or initialize
a fresh installation.  Recovery callbacks are supplied by later slices; absent
both callbacks any incomplete/fenced state stays in the blocked shell.
"""

from __future__ import annotations

import contextlib
import errno
import inspect as inspect_module
import logging
import os
import re
import sqlite3
import stat
import sys
import threading
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from src import config as config_module
from src.config import AppConfig, is_production_env
from src.services import system_backup_storage as storage
from src.services import system_maintenance as maintenance
from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.system_backup_errors import SystemBackupError
from src.services.system_recovery_control import SystemRecoveryControl, _C7_TABLES
from src.services.system_recovery_errors import SystemRecoveryError

try:
    import fcntl
except ModuleNotFoundError:  # Windows: recovery is unsupported there and the lock is never used
    fcntl = None

logger = logging.getLogger("src.services.system_recovery_bootstrap")

LOCK_NAME = "crf-recovery-lifecycle.lock"
MARKER_NAME = generation.MARKER_NAME
ALLOWED_FILESYSTEMS = frozenset({"ext4", "xfs", "btrfs"})
NORMAL_UNAVAILABLE_REASONS = frozenset(
    {"unsupported_platform", "unsupported_filesystem", "unsafe_path", "path_overlap", "initialize_failed"}
)
_LAYOUT_REFUSALS = frozenset({"unsafe_path", "path_overlap"})
_TRANSIENT_LOCK_ERRNOS = frozenset({errno.EMFILE, errno.ENFILE, errno.ENOMEM, errno.EINTR})
_RESERVED_RECOVERY_MARK = ".crf-recovery-"
_CONTROL_COMPANIONS = ("-wal", "-shm", "-journal")
_MAINTENANCE_NORMAL = "normal"
_ALLOWED_RESUME_DIRECTIONS = frozenset({"pre_fence_abort", "target", "rollback"})
_RECOVERY_FINISHED_MESSAGES = {
    "aborted_before_switch": (
        "startup recovery finished: outcome=aborted_before_switch data unchanged; "
        "one more restart is needed before restore, scheduled backups and automatic snapshots work again"
    ),
    "rolled_back": (
        "startup recovery finished: outcome=rolled_back data returned to the state before the restore "
        "and everyone must sign in again; one more restart is needed before restore, scheduled backups "
        "and automatic snapshots work again"
    ),
}
_MOUNT_ESCAPE_RE = re.compile(r"\\([0-7]{3})")


class ProcessLockBusy(RuntimeError):
    """Another live process or bootstrap already owns the installation lock."""


class BootstrapRefused(RuntimeError):
    """Bootstrap refused by a closed reason code (never exposed to clients)."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


class ProcessLockCheckUnavailable(BootstrapRefused):
    """A transient resource error prevented verifying the held process lock."""

    def __init__(self) -> None:
        super().__init__("lock_check_unavailable")


class RecoveryCapabilityUnavailable(RuntimeError):
    """A recovery operation was requested where the capability gate is closed."""


@dataclass(frozen=True)
class MountRecord:
    mount_point: str
    fs_type: str
    device: str


@dataclass(frozen=True)
class NamespaceDevice:
    namespace: str
    device: int
    filesystem: str | None
    supported: bool


@dataclass(frozen=True)
class TrustedPathReport:
    namespaces: tuple[NamespaceDevice, ...]

    @property
    def supported_filesystems(self) -> bool:
        return bool(self.namespaces) and all(item.supported for item in self.namespaces)


@dataclass(frozen=True)
class RecoveryCapability:
    supported_platform: bool
    supported_filesystems: bool
    production_mode: bool
    reload_disabled: bool
    single_process_lock: bool

    @property
    def available(self) -> bool:
        return (
            self.supported_platform
            and self.supported_filesystems
            and self.production_mode
            and self.reload_disabled
            and self.single_process_lock
        )


@dataclass(frozen=True)
class RecoveryResumeOutcome:
    completed: bool
    quiescent: bool
    direction: str = "pre_fence_abort"
    detail_code: str = ""


@dataclass(frozen=True)
class RecoveryStartupCallbacks:
    storage: Any = None
    auth: Any = None


@dataclass(frozen=True)
class StartupRecoveryContext:
    config: AppConfig
    inspection: recovery_types.InstallationInspection
    maintenance_status: str | None


_startup_scope: ContextVar[bool] = ContextVar("crf_recovery_startup_scope", default=False)


@contextlib.contextmanager
def recovery_startup_scope():
    """Let a bare ``start_application(config)`` call finish an interrupted recovery.

    The callbacks are loaded only when there is something to resume, so an
    ordinary start does not depend on the restore code.
    """
    token = _startup_scope.set(True)
    try:
        yield
    finally:
        _startup_scope.reset(token)


class ProcessLockHandle:
    def __init__(self, path: Path, fd: int, pid: int, identity: tuple[int, int]) -> None:
        self.path = path
        self.fd = fd
        self.pid = pid
        self._identity = identity
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def verify(self) -> None:
        if self._closed or self.pid != os.getpid():
            raise BootstrapRefused("lock_replaced")
        try:
            fd_info = os.fstat(self.fd)
            parent_fd = os.open(
                str(self.path.parent),
                os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC,
            )
            try:
                path_fd = os.open(
                    self.path.name,
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=parent_fd,
                )
                try:
                    path_info = os.fstat(path_fd)
                finally:
                    os.close(path_fd)
            finally:
                os.close(parent_fd)
        except OSError as exc:
            if exc.errno in _TRANSIENT_LOCK_ERRNOS:
                raise ProcessLockCheckUnavailable() from exc
            raise BootstrapRefused("lock_replaced") from exc
        identity = (int(fd_info.st_dev), int(fd_info.st_ino))
        if (
            identity != self._identity
            or (int(path_info.st_dev), int(path_info.st_ino)) != self._identity
            or not stat.S_ISREG(path_info.st_mode)
            or path_info.st_uid != os.geteuid()
            or path_info.st_nlink != 1
            or stat.S_IMODE(path_info.st_mode) != 0o600
        ):
            raise BootstrapRefused("lock_replaced")

    def release(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.pid == os.getpid():
            with contextlib.suppress(OSError):
                fcntl.flock(self.fd, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        with _lock_state_lock:
            for key, held in list(_held_locks.items()):
                if held is self:
                    _held_locks.pop(key, None)


_lock_state_lock = threading.Lock()
_held_locks: dict[str, ProcessLockHandle] = {}


def _open_lock_parent(db_parent: Path) -> int:
    try:
        with storage._walk_trusted(db_parent, create=True) as descriptor:
            return os.dup(descriptor)
    except SystemBackupError as exc:
        raise BootstrapRefused("unsafe_path") from exc
    except OSError as exc:
        raise BootstrapRefused("unsafe_path") from exc


def acquire_process_lock(db_path: str | Path) -> ProcessLockHandle:
    """Acquire the process-lifetime exclusive lock in the verified DB parent."""
    db_abs = Path(os.path.abspath(str(db_path)))
    parent = db_abs.parent
    lock_path = parent / LOCK_NAME
    lock_key = os.path.abspath(str(lock_path))
    with _lock_state_lock:
        for key, inherited in list(_held_locks.items()):
            if inherited.pid != os.getpid():
                # Forked child: close only its fd copy; never unlock the parent's lock.
                inherited._closed = True
                with contextlib.suppress(OSError):
                    os.close(inherited.fd)
                _held_locks.pop(key, None)
        held = _held_locks.get(lock_key)
        if held is not None and not held.closed:
            raise ProcessLockBusy("lock_busy")
        parent_fd = _open_lock_parent(parent)
        try:
            flags = os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW | getattr(os, "O_BINARY", 0)
            try:
                fd = os.open(LOCK_NAME, flags, 0o600, dir_fd=parent_fd)
            except OSError as exc:
                raise BootstrapRefused("unsafe_path") from exc
            try:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600
                ):
                    raise BootstrapRefused("unsafe_path")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    raise ProcessLockBusy("lock_busy") from exc
                handle = ProcessLockHandle(
                    lock_path,
                    fd,
                    os.getpid(),
                    (int(info.st_dev), int(info.st_ino)),
                )
                _held_locks[lock_key] = handle
                return handle
            except BaseException:
                with contextlib.suppress(OSError):
                    os.close(fd)
                raise
        finally:
            with contextlib.suppress(OSError):
                os.close(parent_fd)


def _unescape_mount(value: str) -> str:
    return _MOUNT_ESCAPE_RE.sub(lambda match: chr(int(match.group(1), 8)), value)


def parse_mountinfo(text: str) -> tuple[MountRecord, ...]:
    records: list[MountRecord] = []
    for line in text.splitlines():
        parts = line.split()
        if "-" not in parts:
            continue
        separator = parts.index("-")
        if len(parts) < separator + 2 or len(parts) < 5:
            continue
        records.append(
            MountRecord(
                mount_point=_unescape_mount(parts[4]),
                fs_type=parts[separator + 1],
                device=parts[2],
            )
        )
    return tuple(records)


def _mount_device_matches(record: MountRecord, st_dev: int) -> bool:
    try:
        major_text, minor_text = record.device.split(":", 1)
        return (int(major_text), int(minor_text)) == (os.major(st_dev), os.minor(st_dev))
    except (TypeError, ValueError):
        return False


def filesystem_for_path(path: str | Path, records: Sequence[MountRecord], *, st_dev: int | None = None) -> str | None:
    target = os.path.normpath(os.path.abspath(str(path)))
    best_length = -1
    candidates: list[MountRecord] = []
    for record in records:
        mount_point = os.path.normpath(record.mount_point)
        if mount_point == target or mount_point == "/" or target.startswith(mount_point.rstrip("/") + "/"):
            if len(mount_point) > best_length:
                candidates = [record]
                best_length = len(mount_point)
            elif len(mount_point) == best_length:
                candidates.append(record)
    if not candidates:
        return None
    if st_dev is not None:
        matching = [record for record in candidates if _mount_device_matches(record, st_dev)]
        if not matching:
            return None
        return matching[-1].fs_type
    return candidates[-1].fs_type


def _read_mountinfo() -> tuple[MountRecord, ...] | None:
    try:
        text = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
    except OSError:
        return None
    return parse_mountinfo(text)


def _owner_trusted(info: os.stat_result) -> bool:
    return info.st_uid in (0, os.geteuid())


def _walk_existing_prefix(path: Path) -> Path:
    """No-follow walk from /; return the deepest existing trusted directory."""
    absolute = Path(os.path.abspath(str(path)))
    parts = absolute.parts
    try:
        descriptor = os.open(parts[0], os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        raise BootstrapRefused("unsafe_path") from exc
    current = Path(parts[0])
    parent_shared = False
    try:
        for component in parts[1:]:
            try:
                child = os.open(
                    component,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=descriptor,
                )
            except FileNotFoundError:
                return current
            except OSError as exc:
                raise BootstrapRefused("unsafe_path") from exc
            try:
                info = os.fstat(child)
                if not stat.S_ISDIR(info.st_mode) or not _owner_trusted(info):
                    raise BootstrapRefused("unsafe_path")
                writable = bool(stat.S_IMODE(info.st_mode) & 0o022)
                if writable and (parent_shared or not (info.st_mode & stat.S_ISVTX)):
                    raise BootstrapRefused("unsafe_path")
                parent_shared = writable
            except BaseException:
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child
            current = current / component
        return current
    finally:
        with contextlib.suppress(OSError):
            os.close(descriptor)


def _verify_optional_regular_no_symlink(path: Path) -> None:
    parent = path.parent
    try:
        parent_fd = os.open(str(parent), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise BootstrapRefused("unsafe_path") from exc
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(path.name, flags, dir_fd=parent_fd)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise BootstrapRefused("unsafe_path") from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not _owner_trusted(info):
                raise BootstrapRefused("unsafe_path")
        finally:
            os.close(fd)
    finally:
        os.close(parent_fd)


def _reject_overlap(paths: list[str]) -> None:
    def within(path: str, root: str) -> bool:
        try:
            return os.path.commonpath([path, root]) == root
        except ValueError:
            return False

    if len(set(paths)) != len(paths):
        raise BootstrapRefused("path_overlap")
    db_path, marker_path, backup_root, logos, organization_logos, history_objects = paths
    switched = (logos, organization_logos, history_objects)
    if db_path == marker_path:
        raise BootstrapRefused("path_overlap")
    for path in (db_path, marker_path):
        if any(within(path, root) for root in switched):
            raise BootstrapRefused("path_overlap")
        if within(path, backup_root):
            raise BootstrapRefused("path_overlap")
    if any(within(backup_root, root) or within(root, backup_root) for root in switched):
        raise BootstrapRefused("path_overlap")


def _configured_path(raw: str | None, resolved: str) -> Path:
    if raw and Path(raw).is_absolute():
        return Path(os.path.abspath(raw))
    return Path(os.path.abspath(resolved))


def _configured_paths(config: AppConfig) -> tuple[Path, Path, Path, Path]:
    db_path = _configured_path(getattr(getattr(config, "database", None), "path", ""), config.db_path)
    upload_root = _configured_path(getattr(getattr(config, "storage", None), "upload_path", ""), config.upload_path)
    history_root = _configured_path(
        getattr(getattr(config, "storage", None), "design_history_path", ""), config.design_history_path
    )
    backup_root = _configured_path(
        getattr(getattr(config, "storage", None), "system_backup_path", ""), config.system_backup_root
    )
    return db_path, upload_root, history_root, backup_root


def _raw_configured_paths(config: AppConfig) -> tuple[tuple[str, Path], ...]:
    """Unresolved absolute forms of the four configured paths, keeping links and ``..``."""
    base = Path(config_module._CONFIG_DIR)

    def raw_path(raw: str) -> Path:
        path = Path(raw)
        return path if path.is_absolute() else base / path

    database_raw = getattr(getattr(config, "database", None), "path", "") or ""
    storage = getattr(config, "storage", None)
    upload_raw = getattr(storage, "upload_path", "") or ""
    history_raw = getattr(storage, "design_history_path", "") or ""
    backup_raw = getattr(storage, "system_backup_path", "") or ""
    database_path = raw_path(database_raw)
    history_path = raw_path(history_raw) if history_raw else database_path.parent / "design_history"
    backup_path = raw_path(backup_raw) if backup_raw else database_path.parent / "system_backups"
    return (
        ("database.path", database_path),
        ("storage.upload_path", raw_path(upload_raw)),
        ("storage.design_history_path", history_path),
        ("storage.system_backup_path", backup_path),
    )


def _raw_path_with_unresolved_link(config: AppConfig) -> str | None:
    for setting, path in _raw_configured_paths(config):
        if _walk_path_links(Path(os.sep), list(path.parts[1:]), 0):
            return setting
    return None


def configuration_binding(config: AppConfig) -> dict[str, Any]:
    """The settings a restore is prepared for: storage paths and the reserved login name."""
    return {
        "paths": [str(path) for path in _configured_paths(config)],
        "reserved_admin": config.admin.username.strip(),
    }


_coordinator_lock = threading.Lock()


def recovery_coordinator(app: Any, session: Any) -> Any:
    """The one coordinator of this session, created on first use; ``None`` once shutdown began."""
    with _coordinator_lock:
        loop = getattr(app.state, "recovery_loop", None)
        if loop is None:
            return None
        current = getattr(app.state, "recovery_coordinator", None)
        if current is None or not current.belongs_to(session):
            from src.services.system_recovery_coordinator import RecoveryCoordinator

            current = RecoveryCoordinator(app, session, session.config, loop=loop)
            app.state.recovery_coordinator = current
        return current


def close_recovery_coordinator(app: Any, session: Any) -> Any:
    """Refuse new coordinators and return the existing one, so that shutdown can stop it."""
    with _coordinator_lock:
        app.state.recovery_loop = None
        current = getattr(app.state, "recovery_coordinator", None)
        return current if current is not None and current.belongs_to(session) else None


def _namespace_paths(config: AppConfig) -> tuple[tuple[str, Path], ...]:
    db_path, upload_root, history_root, backup_root = _configured_paths(config)
    return (
        ("database", db_path.parent),
        ("logos", upload_root / "logos"),
        ("organization_logos", upload_root / "organization-logos"),
        ("design_history_objects", history_root / "objects"),
        ("system_backup_control", backup_root),
    )


def validate_trusted_paths(config: AppConfig) -> TrustedPathReport:
    """Verify no-follow path chains, real containment and per-namespace filesystems."""
    records = _read_mountinfo()
    devices: list[NamespaceDevice] = []
    existing_identities: dict[tuple[int, int], str] = {}
    for namespace, path in _namespace_paths(config):
        prefix = _walk_existing_prefix(path)
        try:
            info = os.stat(prefix, follow_symlinks=False)
        except OSError as exc:
            raise BootstrapRefused("unsafe_path") from exc
        if not stat.S_ISDIR(info.st_mode):
            raise BootstrapRefused("unsafe_path")
        fs_type = filesystem_for_path(prefix, records, st_dev=int(info.st_dev)) if records is not None else None
        supported = fs_type in ALLOWED_FILESYSTEMS
        devices.append(
            NamespaceDevice(namespace=namespace, device=int(info.st_dev), filesystem=fs_type, supported=supported)
        )
        if os.path.abspath(str(prefix)) == os.path.abspath(str(path)):
            identity = (int(info.st_dev), int(info.st_ino))
            prior = existing_identities.get(identity)
            if prior is not None:
                raise BootstrapRefused("path_overlap")
            existing_identities[identity] = namespace

    db_path, upload_root, history_root, backup_root = _configured_paths(config)
    marker_path = db_path.parent / MARKER_NAME
    _verify_optional_regular_no_symlink(db_path)
    _verify_optional_regular_no_symlink(marker_path)

    resolved = [
        os.path.realpath(str(db_path)),
        os.path.realpath(str(marker_path)),
        os.path.realpath(str(backup_root)),
        os.path.realpath(str(upload_root / "logos")),
        os.path.realpath(str(upload_root / "organization-logos")),
        os.path.realpath(str(history_root / "objects")),
    ]
    _reject_overlap(resolved)
    return TrustedPathReport(namespaces=tuple(devices))


def _compute_capability(report: TrustedPathReport | None, *, lock_acquired: bool) -> RecoveryCapability:
    production = is_production_env()
    return RecoveryCapability(
        supported_platform=sys.platform == "linux",
        supported_filesystems=report.supported_filesystems if report is not None else False,
        production_mode=production,
        reload_disabled=production and "--reload" not in sys.argv,
        single_process_lock=lock_acquired,
    )


def _unavailable_capability(capability: RecoveryCapability) -> RecoveryCapability:
    return RecoveryCapability(
        supported_platform=capability.supported_platform,
        supported_filesystems=False,
        production_mode=capability.production_mode,
        reload_disabled=capability.reload_disabled,
        single_process_lock=False,
    )


def _read_maintenance_status(config: AppConfig) -> str | None:
    try:
        control = SystemRecoveryControl(config)
        try:
            return control.maintenance_status()
        finally:
            control.close()
    except Exception:  # noqa: BLE001 - unknown status is not normal
        return None


@dataclass(frozen=True)
class ShutdownOutcome:
    closed: bool
    retained_reason: str = ""


class ApplicationBootstrapSession:
    def __init__(
        self,
        *,
        config: AppConfig,
        mode: str,
        capability: RecoveryCapability,
        controller: maintenance.MaintenanceController | None = None,
        provider: generation.SystemRecoveryGenerationProvider | None = None,
        lock: ProcessLockHandle | None = None,
        controller_cm: Any = None,
        controller_registration: Any = None,
        public_code: str | None = None,
        state: str = "unknown",
        reason_code: str = "ok",
        snapshot: recovery_types.GenerationSnapshot | None = None,
        legacy_fresh_verified: bool = False,
    ) -> None:
        self.config = config
        self.mode = mode
        self.capability = capability
        self.controller = controller
        self.provider = provider
        self.lock = lock
        self._controller_cm = controller_cm
        self._registration = controller_registration
        self.public_code = public_code
        self.state = state
        self.reason_code = reason_code
        self.snapshot = snapshot
        self._legacy_fresh_verified = legacy_fresh_verified
        self._lifecycle_pid = os.getpid()
        self._auth_lock = threading.RLock()
        self._auth_binding: Any = None
        self._auth_binding_closed = False
        self._auth_admission_closed = False
        self._shutdown_done = False
        self._shutdown_incomplete = False
        self._shutdown_outcome: ShutdownOutcome | None = None

    @property
    def starts_business(self) -> bool:
        return self.mode in {"normal", "normal_unavailable", "recovery_audit"}

    @property
    def audit_only(self) -> bool:
        return self.mode == "recovery_audit"

    @property
    def recovery_auth_binding(self) -> Any:
        binding = self._auth_binding
        if binding is None or self._auth_binding_closed or getattr(binding, "closed", False):
            return None
        return binding

    @property
    def recovery_auth_blocked(self) -> bool:
        return self._auth_admission_closed

    def validate_recovery_auth_lifecycle(self) -> None:
        if self._lifecycle_pid != os.getpid():
            raise BootstrapRefused("process_changed")
        if self._shutdown_done or self._shutdown_incomplete or self._auth_admission_closed:
            raise BootstrapRefused("lifecycle_closed")
        if self.mode in {"normal", "recovery_audit"}:
            if self.state != recovery_types.INITIALIZED or not self.starts_business:
                raise BootstrapRefused("lifecycle_closed")
            if self.provider is None or self.lock is None or self.controller is None:
                raise BootstrapRefused("lifecycle_closed")
            self.lock.verify()
            return
        if self.mode == "normal_unavailable":
            if not self._legacy_fresh_verified:
                raise BootstrapRefused("legacy_unverified")
            capability = self.capability
            if (
                self.state != "unavailable"
                or self.reason_code not in NORMAL_UNAVAILABLE_REASONS
                or not self.starts_business
                or self.audit_only
                or capability.available
                or self.provider is not None
                or self.lock is not None
                or self.controller is not None
                or self.snapshot is not None
            ):
                raise BootstrapRefused("legacy_invalid")
            if self.reason_code == "unsupported_platform":
                if capability.supported_platform is not False:
                    raise BootstrapRefused("legacy_invalid")
            elif capability.supported_platform is not True or capability.supported_filesystems is not False:
                raise BootstrapRefused("legacy_invalid")
            return
        raise BootstrapRefused("lifecycle_mode_invalid")

    def _close_generation_auth_admission(self) -> None:
        self._auth_admission_closed = True
        if self.controller is not None:
            self.controller.mark_blocked()

    def _close_legacy_auth_admission(self) -> None:
        self._auth_admission_closed = True

    def bind_recovery_auth(self) -> Any:
        from src.services import system_recovery_auth as recovery_auth

        with self._auth_lock:
            existing = self._auth_binding
            if existing is not None:
                if self._auth_binding_closed or getattr(existing, "closed", False):
                    raise recovery_auth.RecoveryAuthError(recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST)
                existing.resolve()
                return existing
            if self._shutdown_done or self._shutdown_incomplete or self._auth_admission_closed:
                raise recovery_auth.RecoveryAuthError(recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST)
            if self.mode == "blocked":
                raise recovery_auth.RecoveryAuthError(recovery_auth.RECOVERY_AUTH_BLOCKED)
            if self.controller is not None:
                close_admission = self._close_generation_auth_admission
            else:
                close_admission = self._close_legacy_auth_admission
            binding = recovery_auth.register_recovery_auth_binding(
                self,
                validate_lifecycle=self.validate_recovery_auth_lifecycle,
                close_admission=close_admission,
            )
            self._auth_binding = binding
            return binding

    def _verified_recovery_snapshot(self, request_id: str) -> recovery_types.GenerationSnapshot:
        """Prove that ``request_id`` moved this session exactly one generation forward and ended."""
        previous = self.snapshot
        if self.mode != "normal" or self.provider is None or previous is None:
            raise BootstrapRefused("rebind_mode_refused")
        control = SystemRecoveryControl(self.config)
        try:
            view = control.get_request(request_id)
            status = control.maintenance_status()
        finally:
            control.close()
        if view.phase not in {"completed", "rolled_back"} or view.generation != previous.generation:
            raise BootstrapRefused("rebind_request_refused")
        inspection = generation.inspect_startup(self.config)
        current = self.provider.snapshot()
        if (
            status != _MAINTENANCE_NORMAL
            or inspection.state != recovery_types.INITIALIZED
            or inspection.pending_fence is not None
            or inspection.active_request_pending
            or not inspection.active_db_present
            or inspection.snapshot != current
        ):
            raise BootstrapRefused("rebind_state_refused")
        if (
            (current.installation_id, current.control_id) != (previous.installation_id, previous.control_id)
            or current.counter != previous.counter + 1
            or current.generation == previous.generation
        ):
            raise BootstrapRefused("rebind_generation_refused")
        return current

    def rebind_after_recovery(self, request_id: str, *, hold_requests: bool = False, may_open: Any = None) -> None:
        """Serve the restored or rolled-back state without a restart; stay blocked on any doubt."""
        controller = self.controller
        if controller is None:
            raise BootstrapRefused("rebind_mode_refused")

        def rebind() -> None:
            snapshot = self._verified_recovery_snapshot(request_id)
            # Tokens and frozen contexts of the previous generation end with the old binding.
            self._close_managed_auth_binding()
            self.snapshot = snapshot
            self._auth_binding = None
            self._auth_binding_closed = False
            self.bind_recovery_auth()

        # Lock order: authentication before maintenance, as in shutdown.
        with self._auth_lock:
            try:
                controller.reopen_after_recovery(rebind, hold_requests=hold_requests, may_open=may_open)
            except BaseException:
                self._close_generation_auth_admission()
                raise

    def _close_managed_auth_binding(self) -> None:
        binding = self._auth_binding
        if binding is None or self._auth_binding_closed:
            return
        if getattr(binding, "closed", False):
            self._auth_binding_closed = True
            return
        binding.close()
        if not getattr(binding, "closed", False):
            raise RuntimeError("auth_binding_close_incomplete")
        self._auth_binding_closed = True

    def close_recovery_auth_binding(self) -> None:
        with self._auth_lock:
            try:
                self._close_managed_auth_binding()
            except Exception as exc:  # noqa: BLE001 - bounded failure; keep ownership retained
                if self.controller is not None:
                    self.controller.mark_blocked()
                raise RuntimeError("auth_binding_close_failed") from exc

    def block_after_auth_binding_failure(self) -> None:
        with self._auth_lock:
            self.mode = "blocked"
            self.state = "blocked"
            self.reason_code = "auth_binding_failed"
            self.public_code = maintenance.MAINTENANCE_RECOVERY_BLOCKED
            if self.controller is not None:
                self.controller.mark_blocked()
                return
            controller = maintenance.MaintenanceController.blocked(
                config=self.config,
                public_code=maintenance.MAINTENANCE_RECOVERY_BLOCKED,
            )
            self.controller = controller
            self._registration = maintenance.register_controller(controller)

    def require_recovery_capability(self) -> None:
        if not self.capability.available:
            raise RecoveryCapabilityUnavailable("recovery capability unavailable")

    def note_shutdown_failure(self) -> None:
        self._shutdown_incomplete = True
        if self.controller is not None:
            self.controller.mark_blocked()

    def owned_work_drained(self) -> bool:
        if self._shutdown_incomplete:
            return False
        if self.controller is None:
            return True
        return not self.controller.has_owned_work()

    def normal_shutdown_allowed(self) -> bool:
        if not self.starts_business or self.audit_only or self._shutdown_incomplete:
            return False
        if self.controller is None:
            return True
        snapshot = self.controller.snapshot()
        return snapshot.admission_open and snapshot.engine_allowed and snapshot.public_code is None

    def shutdown(self) -> ShutdownOutcome:
        if self._shutdown_done:
            return self._shutdown_outcome or ShutdownOutcome(True, "")
        controller = self.controller
        if self._shutdown_incomplete:
            if controller is not None:
                controller.mark_blocked()
            return ShutdownOutcome(False, "shutdown_incomplete")
        if controller is not None:
            controller.mark_blocked()
            if controller.has_owned_work():
                return ShutdownOutcome(False, "owned_work_active")
        with self._auth_lock:
            try:
                self._close_managed_auth_binding()
            except Exception:  # noqa: BLE001 - retain provider/lock while auth remains authoritative
                if controller is not None:
                    controller.mark_blocked()
                return ShutdownOutcome(False, "auth_binding_close_failed")
        if self.provider is not None:
            try:
                self.provider.close()
            except Exception:  # noqa: BLE001 - unreadable provider cannot release lifecycle lock
                if controller is not None:
                    controller.mark_blocked()
                return ShutdownOutcome(False, "provider_close_failed")
            self.provider = None
        if controller is not None and controller.has_owned_work():
            return ShutdownOutcome(False, "owned_work_active")
        if self._registration is not None:
            try:
                self._registration.close()
            except Exception:  # noqa: BLE001 - retaining lock is safer than a dangling controller
                if controller is not None:
                    controller.mark_blocked()
                return ShutdownOutcome(False, "registration_close_failed")
            self._registration = None
        if self._controller_cm is not None:
            with contextlib.suppress(Exception):
                self._controller_cm.__exit__(None, None, None)
            self._controller_cm = None
        if self.lock is not None:
            self.lock.release()
            self.lock = None
        self._shutdown_done = True
        self._shutdown_outcome = ShutdownOutcome(True, "")
        return self._shutdown_outcome


def _blocked_session(
    config: AppConfig,
    *,
    capability: RecoveryCapability,
    lock: ProcessLockHandle | None,
    provider: generation.SystemRecoveryGenerationProvider | None,
    reason_code: str,
    controller: maintenance.MaintenanceController | None = None,
    registration: Any = None,
) -> ApplicationBootstrapSession:
    if provider is not None:
        try:
            provider.close()
            provider = None
        except Exception:  # noqa: BLE001 - retain provider so shutdown stays fail-closed
            pass
    if controller is None:
        controller = maintenance.MaintenanceController.blocked(
            config=config, public_code=maintenance.MAINTENANCE_RECOVERY_BLOCKED
        )
    else:
        controller.mark_blocked()
    if registration is None:
        registration = maintenance.register_controller(controller)
    return ApplicationBootstrapSession(
        config=config,
        mode="blocked",
        capability=capability,
        controller=controller,
        provider=provider,
        lock=lock,
        controller_registration=registration,
        public_code=maintenance.MAINTENANCE_RECOVERY_BLOCKED,
        state="blocked",
        reason_code=reason_code,
    )


def _valid_resume_outcome(outcome: Any) -> bool:
    return (
        isinstance(outcome, RecoveryResumeOutcome)
        and outcome.completed is True
        and outcome.quiescent is True
        and outcome.direction in _ALLOWED_RESUME_DIRECTIONS
    )


def _unavailable_session(
    config: AppConfig,
    *,
    capability: RecoveryCapability,
    reason_code: str,
) -> ApplicationBootstrapSession:
    if reason_code in _LAYOUT_REFUSALS:
        logger.warning("system recovery unavailable: reason=%s", reason_code)
    return ApplicationBootstrapSession(
        config=config,
        mode="normal_unavailable",
        capability=_unavailable_capability(capability),
        state="unavailable",
        reason_code=reason_code,
        legacy_fresh_verified=True,
    )


def _release_startup_resources(
    lock: ProcessLockHandle,
    provider: generation.SystemRecoveryGenerationProvider | None,
    registration: Any,
) -> bool:
    try:
        if provider is not None:
            provider.close()
        registration.close()
    except Exception:  # noqa: BLE001 - cannot prove release, stay blocked
        return False
    lock.release()
    return True


def _log_initialization_failure(failure: BaseException) -> None:
    while failure.__cause__ is not None:
        failure = failure.__cause__
    number = getattr(failure, "errno", None)
    logger.warning(
        "system recovery unavailable: reason=initialize_failed error=%s%s",
        type(failure).__name__,
        "" if number is None else f" errno={number}",
    )


def create_blocked_session(config: AppConfig, *, reason_code: str = "startup_failure") -> ApplicationBootstrapSession:
    """Build a generic blocked shell when an unexpected startup boundary failure occurs."""
    return _blocked_session(
        config,
        capability=_compute_capability(None, lock_acquired=False),
        lock=None,
        provider=None,
        reason_code=reason_code,
    )


async def _resume_incomplete_recovery(
    config: AppConfig,
    inspection: recovery_types.InstallationInspection,
    maintenance_status: str | None,
    callbacks: RecoveryStartupCallbacks | None,
    capability: RecoveryCapability,
    lock: ProcessLockHandle,
) -> tuple[generation.SystemRecoveryGenerationProvider | None, recovery_types.GenerationSnapshot | None, str]:
    if callbacks is None and _startup_scope.get():
        try:
            from src.services.system_recovery_startup import startup_callbacks
        except ImportError:
            return None, None, "callbacks_unavailable"
        callbacks = startup_callbacks()
    if callbacks is None or callbacks.storage is None or callbacks.auth is None:
        return None, None, "callbacks_missing"
    storage_callback = callbacks.storage
    auth_callback = callbacks.auth
    if not callable(getattr(storage_callback, "resume_startup", None)) or not callable(
        getattr(auth_callback, "verify_readiness", None)
    ):
        return None, None, "callbacks_invalid"
    if not capability.available:
        return None, None, "recovery_unavailable"
    context = StartupRecoveryContext(config=config, inspection=inspection, maintenance_status=maintenance_status)
    try:
        storage_outcome = storage_callback.resume_startup(context)
        if inspect_module.isawaitable(storage_outcome):
            storage_outcome = await storage_outcome
        auth_outcome = auth_callback.verify_readiness(context)
        if inspect_module.isawaitable(auth_outcome):
            auth_outcome = await auth_outcome
    except Exception:  # noqa: BLE001 - callback failure stays blocked
        return None, None, "callback_failed"
    if not _valid_resume_outcome(storage_outcome) or not _valid_resume_outcome(auth_outcome):
        return None, None, "callbacks_unverified"
    try:
        lock.verify()
    except BootstrapRefused as exc:
        return None, None, exc.reason_code
    try:
        post = generation.inspect_startup(config)
    except Exception:  # noqa: BLE001 - unknown post state stays blocked
        return None, None, "recovery_incomplete"
    if (
        post.state != recovery_types.INITIALIZED
        or post.pending_fence is not None
        or post.active_request_pending
        or not post.active_db_present
        or post.snapshot is None
    ):
        return None, None, "recovery_incomplete"
    if _read_maintenance_status(config) != _MAINTENANCE_NORMAL:
        return None, None, "recovery_incomplete"
    provider = generation.SystemRecoveryGenerationProvider(config)
    try:
        snapshot = provider.load()
        if snapshot != post.snapshot:
            raise RuntimeError("snapshot mismatch")
        lock.verify()
    except BootstrapRefused as exc:
        with contextlib.suppress(Exception):
            provider.close()
        return None, None, exc.reason_code
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            provider.close()
        return None, None, "recovery_incomplete"
    detail_code = getattr(auth_outcome, "detail_code", "")
    if isinstance(detail_code, str) and detail_code in _RECOVERY_FINISHED_MESSAGES:
        logger.warning("%s", _RECOVERY_FINISHED_MESSAGES[detail_code])
    return provider, snapshot, "ok"


def _entry_exists(path: Path) -> bool:
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


_MAX_LINK_HOPS = 40


def _unresolved_symlink(path: Path) -> bool:
    """True when an unresolvable path passes through a symlink whose target is missing."""
    return _walk_path_links(Path(os.sep), list(Path(os.path.abspath(str(path))).parts[1:]), 0)


def _walk_path_links(current: Path, pending: list[str], hops: int) -> bool:
    while pending:
        name = pending.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            current = current.parent
            continue
        candidate = current / name
        try:
            info = os.lstat(candidate)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        if not stat.S_ISLNK(info.st_mode):
            current = candidate
            continue
        if hops >= _MAX_LINK_HOPS:
            return True
        try:
            target = Path(os.readlink(candidate))
        except OSError:
            return True
        base = target if target.is_absolute() else current / target
        try:
            os.stat(base)
        except OSError:
            return True
        # Resolve .. only after traversing preceding links, as the kernel does.
        if target.is_absolute():
            current = Path(os.sep)
            pending = list(target.parts[1:]) + pending
        else:
            pending = list(target.parts) + pending
        hops += 1
    return False


def _reserved_name_present(raw: Path) -> bool:
    try:
        directory = Path(os.path.realpath(raw))
        info = os.stat(directory)
    except FileNotFoundError:
        return _unresolved_symlink(raw)
    except OSError:
        return True
    if not stat.S_ISDIR(info.st_mode):
        return True
    try:
        with os.scandir(directory) as entries:
            return any(_RESERVED_RECOVERY_MARK in entry.name for entry in entries)
    except OSError:
        return True


def _backup_data_present(root: Path) -> bool:
    for name in storage._LAYOUT:
        path = root / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return True
        if not stat.S_ISDIR(info.st_mode):
            return True
        try:
            with os.scandir(path) as entries:
                if next(entries, None) is not None:
                    return True
        except OSError:
            return True
    return False


def _control_has_recovery_state(root: Path) -> bool:
    control = root / "control.sqlite3"
    try:
        info = control.lstat()
    except FileNotFoundError:
        info = None
    except OSError:
        return True
    if info is not None and not stat.S_ISREG(info.st_mode):
        return True
    if info is None or info.st_size == 0:
        return any(
            _entry_exists(root / (control.name + suffix)) for suffix in _CONTROL_COMPANIONS
        ) or _backup_data_present(root)
    if _entry_exists(root / "control.sqlite3-journal"):
        return True
    try:
        wal = (root / "control.sqlite3-wal").lstat()
    except FileNotFoundError:
        wal = None
    except OSError:
        return True
    if wal is not None and not stat.S_ISREG(wal.st_mode):
        return True
    # An empty WAL needs no replay. Opening its short index may fail again on a full disk.
    replay = wal is not None and wal.st_size > 0
    try:
        if replay and not stat.S_ISREG((root / "control.sqlite3-shm").lstat().st_mode):
            return True
        uri = control.as_uri() + ("?mode=ro" if replay else "?mode=ro&immutable=1")
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=10.0)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if any(name.startswith("recovery_") for name in tables):
                return True
            if _C7_TABLES.issubset(tables) and db.execute("SELECT generation FROM policy WHERE id = 1").fetchone():
                return False
    except (OSError, sqlite3.Error):
        return True
    # C7 completes an incomplete store with automatic retention enabled by default.
    return _backup_data_present(root)


def _backup_root_has_state(raw: Path) -> bool:
    try:
        root = Path(os.path.realpath(raw))
        info = os.stat(root)
    except FileNotFoundError:
        return _unresolved_symlink(raw)
    except OSError:
        return True
    if not stat.S_ISDIR(info.st_mode):
        return True
    try:
        with os.scandir(root) as entries:
            names = [entry.name for entry in entries]
    except OSError:
        return True
    if "recovery" in names or any(_RESERVED_RECOVERY_MARK in name for name in names):
        return True
    return _control_has_recovery_state(root)


def _recovery_state_present(config: AppConfig) -> bool:
    """Read-only: True when recovery state exists or cannot be ruled out."""
    try:
        db_path, upload_root, history_root, backup_root = _configured_paths(config)
        paths = (db_path,) + tuple(path for _, path in _namespace_paths(config))
        if any(_unresolved_symlink(path) for path in paths):
            return True
        parents = (db_path.parent, Path(os.path.realpath(db_path)).parent, upload_root, history_root)
        if any(_reserved_name_present(parent) for parent in parents):
            return True
        return _backup_root_has_state(backup_root)
    except Exception:  # noqa: BLE001 - unreadable state is uncertain
        return True


def _unsupported_platform_has_anchor(config: AppConfig) -> bool:
    try:
        inspection = generation.inspect_installation(config)
    except Exception:  # noqa: BLE001 - unknown installation state is never fresh
        return True
    if inspection.state == recovery_types.BLOCKED_INVALID_CONTROL:
        return _recovery_state_present(config)
    return inspection.state != recovery_types.FRESH


async def start_application(
    config: AppConfig, *, callbacks: RecoveryStartupCallbacks | None = None
) -> ApplicationBootstrapSession:
    """Decide ordinary startup, unsupported-fresh ordinary startup, or blocked shell."""
    if sys.platform != "linux":
        capability = RecoveryCapability(
            supported_platform=False,
            supported_filesystems=False,
            production_mode=is_production_env(),
            reload_disabled=is_production_env() and "--reload" not in sys.argv,
            single_process_lock=False,
        )
        if _unsupported_platform_has_anchor(config):
            return _blocked_session(
                config, capability=capability, lock=None, provider=None, reason_code="unsupported_platform"
            )
        return ApplicationBootstrapSession(
            config=config,
            mode="normal_unavailable",
            capability=capability,
            state="unavailable",
            reason_code="unsupported_platform",
            legacy_fresh_verified=True,
        )

    unsafe_setting = _raw_path_with_unresolved_link(config)
    if unsafe_setting is not None:
        logger.warning("system recovery blocked: reason=unsafe_path setting=%s", unsafe_setting)
        capability = _compute_capability(None, lock_acquired=False)
        return _blocked_session(config, capability=capability, lock=None, provider=None, reason_code="unsafe_path")

    try:
        report = validate_trusted_paths(config)
    except BootstrapRefused as exc:
        capability = _compute_capability(None, lock_acquired=False)
        if exc.reason_code in _LAYOUT_REFUSALS and not _recovery_state_present(config):
            return _unavailable_session(config, capability=capability, reason_code=exc.reason_code)
        return _blocked_session(config, capability=capability, lock=None, provider=None, reason_code=exc.reason_code)

    try:
        lock = acquire_process_lock(_configured_paths(config)[0])
    except ProcessLockBusy:
        capability = _compute_capability(report, lock_acquired=False)
        return _blocked_session(config, capability=capability, lock=None, provider=None, reason_code="lock_busy")
    except BootstrapRefused as exc:
        capability = _compute_capability(report, lock_acquired=False)
        if exc.reason_code in _LAYOUT_REFUSALS and not _recovery_state_present(config):
            return _unavailable_session(config, capability=capability, reason_code=exc.reason_code)
        return _blocked_session(config, capability=capability, lock=None, provider=None, reason_code=exc.reason_code)
    capability = _compute_capability(report, lock_acquired=True)

    provisional = maintenance.MaintenanceController.blocked(
        config=config, public_code=maintenance.MAINTENANCE_RECOVERY_BLOCKED
    )
    provisional.attach_process_lock(lock)
    registration = maintenance.register_controller(provisional)
    provider: generation.SystemRecoveryGenerationProvider | None = None
    try:
        lock.verify()
        try:
            inspection = generation.inspect_startup(config)
        except Exception:  # noqa: BLE001 - unknown inspection stays blocked
            return _blocked_session(
                config,
                capability=capability,
                lock=lock,
                provider=None,
                reason_code="inspection_failed",
                controller=provisional,
                registration=registration,
            )
        lock.verify()

        if inspection.state == recovery_types.BLOCKED_INVALID_CONTROL and not _recovery_state_present(config):
            root = _configured_paths(config)[3].lstat()
            unsafe = root.st_uid != os.geteuid() or stat.S_IMODE(root.st_mode) != 0o700
            if _release_startup_resources(lock, provider, registration):
                reason = "unsafe_path" if unsafe else "initialize_failed"
                if not unsafe:
                    logger.warning("system recovery unavailable: reason=initialize_failed state=%s", inspection.state)
                return _unavailable_session(config, capability=capability, reason_code=reason)

        if not report.supported_filesystems:
            if inspection.state == recovery_types.FRESH:
                registration.close()
                lock.release()
                capability_unsupported = RecoveryCapability(
                    supported_platform=capability.supported_platform,
                    supported_filesystems=False,
                    production_mode=capability.production_mode,
                    reload_disabled=capability.reload_disabled,
                    single_process_lock=False,
                )
                return ApplicationBootstrapSession(
                    config=config,
                    mode="normal_unavailable",
                    capability=capability_unsupported,
                    state="unavailable",
                    reason_code="unsupported_filesystem",
                    legacy_fresh_verified=True,
                )
            return _blocked_session(
                config,
                capability=capability,
                lock=lock,
                provider=None,
                reason_code="unsupported_filesystem",
                controller=provisional,
                registration=registration,
            )

        if inspection.state == recovery_types.FRESH:
            provider = generation.SystemRecoveryGenerationProvider(config)
            try:
                snapshot = provider.initialize()
                marker = generation.read_marker(config)
                if (
                    marker is None
                    or marker.installation_id != snapshot.installation_id
                    or marker.control_id != snapshot.control_id
                    or marker.fence_counter != snapshot.counter
                ):
                    raise RuntimeError("marker verification failed")
                lock.verify()
            except BootstrapRefused as exc:
                return _blocked_session(
                    config,
                    capability=capability,
                    lock=lock,
                    provider=provider,
                    reason_code=exc.reason_code,
                    controller=provisional,
                    registration=registration,
                )
            except Exception as exc:  # noqa: BLE001
                _log_initialization_failure(exc)
                if (
                    isinstance(exc, (OSError, sqlite3.Error, SystemBackupError, SystemRecoveryError))
                    and not _recovery_state_present(config)
                    and _release_startup_resources(lock, provider, registration)
                ):
                    return _unavailable_session(config, capability=capability, reason_code="initialize_failed")
                return _blocked_session(
                    config,
                    capability=capability,
                    lock=lock,
                    provider=provider,
                    reason_code="initialize_failed",
                    controller=provisional,
                    registration=registration,
                )
            mode = "normal"
        elif inspection.state != recovery_types.INITIALIZED and not (
            # The live database is parked while a restore switches; the resume below can put it back.
            inspection.state == recovery_types.BLOCKED_ACTIVE_MISSING and inspection.active_request_pending
        ):
            logger.warning("system recovery blocked: reason=inspection_blocked state=%s", inspection.state)
            return _blocked_session(
                config,
                capability=capability,
                lock=lock,
                provider=None,
                reason_code="inspection_blocked",
                controller=provisional,
                registration=registration,
            )
        else:
            maintenance_status = _read_maintenance_status(config)
            if maintenance_status is None:
                return _blocked_session(
                    config,
                    capability=capability,
                    lock=lock,
                    provider=None,
                    reason_code="status_unavailable",
                    controller=provisional,
                    registration=registration,
                )
            clean = (
                inspection.pending_fence is None
                and not inspection.active_request_pending
                and inspection.active_db_present
                and maintenance_status == _MAINTENANCE_NORMAL
            )
            if not clean:
                provider, snapshot, reason = await _resume_incomplete_recovery(
                    config, inspection, maintenance_status, callbacks, capability, lock
                )
                if provider is None or snapshot is None:
                    return _blocked_session(
                        config,
                        capability=capability,
                        lock=lock,
                        provider=None,
                        reason_code=reason,
                        controller=provisional,
                        registration=registration,
                    )
                mode = "recovery_audit"
            else:
                provider = generation.SystemRecoveryGenerationProvider(config)
                try:
                    snapshot = provider.load()
                    if snapshot != inspection.snapshot:
                        raise RuntimeError("snapshot mismatch")
                    lock.verify()
                except BootstrapRefused as exc:
                    return _blocked_session(
                        config,
                        capability=capability,
                        lock=lock,
                        provider=provider,
                        reason_code=exc.reason_code,
                        controller=provisional,
                        registration=registration,
                    )
                except Exception:  # noqa: BLE001
                    return _blocked_session(
                        config,
                        capability=capability,
                        lock=lock,
                        provider=provider,
                        reason_code="load_failed",
                        controller=provisional,
                        registration=registration,
                    )
                mode = "normal"

        if provisional.has_owned_work():
            return _blocked_session(
                config,
                capability=capability,
                lock=lock,
                provider=provider,
                reason_code="owned_work_active",
                controller=provisional,
                registration=registration,
            )

        controller = maintenance.MaintenanceController(config=config)
        controller.attach_process_lock(lock)
        registration.replace(controller)
        return ApplicationBootstrapSession(
            config=config,
            mode=mode,
            capability=capability,
            controller=controller,
            provider=provider,
            lock=lock,
            controller_registration=registration,
            state=recovery_types.INITIALIZED,
            reason_code="ok",
            snapshot=snapshot,
        )
    except BootstrapRefused as exc:
        return _blocked_session(
            config,
            capability=capability,
            lock=lock,
            provider=provider,
            reason_code=exc.reason_code,
            controller=provisional,
            registration=registration,
        )
    except Exception:  # noqa: BLE001 - unexpected startup failure owns lock/resources
        return _blocked_session(
            config,
            capability=capability,
            lock=lock,
            provider=provider,
            reason_code="startup_failed",
            controller=provisional,
            registration=registration,
        )
    except BaseException:
        if provider is not None:
            with contextlib.suppress(Exception):
                provider.close()
        active_controller = registration.controller
        has_work = provisional.has_owned_work() or (
            active_controller is not None and active_controller.has_owned_work()
        )
        if has_work:
            provisional.mark_blocked()
            if active_controller is not None and active_controller is not provisional:
                active_controller.mark_blocked()
        else:
            registration.close()
            lock.release()
        raise


def initialize_hermetic_installation(config: AppConfig) -> recovery_types.GenerationSnapshot:
    """Test-session only: initialize/load a synthetic installation via the real provider."""
    lock = acquire_process_lock(_configured_paths(config)[0])
    provider: generation.SystemRecoveryGenerationProvider | None = None
    try:
        report = validate_trusted_paths(config)
        if not report.supported_filesystems:
            raise RuntimeError("synthetic test filesystem unsupported")
        inspection = generation.inspect_installation(config)
        provider = generation.SystemRecoveryGenerationProvider(config)
        if inspection.state == recovery_types.FRESH:
            snapshot = provider.initialize()
            marker = generation.read_marker(config)
            if marker is None or marker.installation_id != snapshot.installation_id:
                raise RuntimeError("synthetic marker verification failed")
            return snapshot
        if inspection.state == recovery_types.INITIALIZED:
            return provider.load()
        raise RuntimeError(f"synthetic installation not usable: {inspection.state}")
    finally:
        if provider is not None:
            with contextlib.suppress(Exception):
                provider.close()
        lock.release()
