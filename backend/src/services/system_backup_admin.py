"""C7-D current-admin API service: frozen envelope projection, bounded transport and policy review.

This module is deliberately thin over the returned A/B/C seams. It owns only:

* serialization of ``Run``/``SetSummary``/record/status into the frozen HTTP envelope;
* bounded, paginated browsing through C's verified package reader;
* a policy-preview registry whose hash binds actor/policy/generation/catalog;
* the standard-library bounded ZIP spool transport (no whole-file memory, no second
  retained set, pinned source through spool+stream, owned temp cleanup only).

It never reads live design/Logo for browsing, never executes captured SQL and never
treats an unknown value as a real zero.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import AppConfig
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_reader as reader
from src.services import system_backup_retention as retention
from src.services import system_backup_scheduler as scheduler
from src.services import system_backup_storage as storage
from src.services.system_backup_control import ControlStore, Principal, RunView, SetDescriptor
from src.services.system_backup_types import MAX_SET_BYTES
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_INTEGRITY_FAILED,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_NOT_FOUND,
    SYSTEM_BACKUP_PREVIEW_EXPIRED,
    SYSTEM_BACKUP_PREVIEW_LIMIT,
    SYSTEM_BACKUP_PREVIEW_MISMATCH,
    SYSTEM_BACKUP_RESULT_CHANGED,
    SYSTEM_BACKUP_STALE_STATE,
    SYSTEM_BACKUP_STORAGE_FULL,
    SystemBackupError,
)

TRANSPORT_OVERHEAD_BYTES = 128 * 1024 * 1024
_CHUNK = 1024 * 1024
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_TERMINAL = frozenset({"complete", "failed", "interrupted", "cancelled"})
_POLICY_TTL_SECONDS = 600.0
_POLICY_PREVIEWS: dict[str, "_StoredPolicyPreview"] = {}
_POLICY_LOCK = __import__("threading").Lock()


def _invalid(detail: str = "备份请求参数不合法") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, detail, 400)


# --- identity / scope ------------------------------------------------------


def principal(user) -> Principal:
    """A safe principal projection; the bearer token is never stored or logged."""
    return Principal(user_id=int(user.id), username=str(user.username), auth_version=int(user.auth_version))


# --- Run / SetSummary / status --------------------------------------------


def run_payload(run: RunView, set_descriptor: SetDescriptor | None) -> dict[str, Any]:
    """Project one run into the frozen ``Run`` envelope with confirmed progress only."""
    if run.status == "complete" and set_descriptor is not None:
        done = int(set_descriptor.active_project_count)
        total: int | None = int(set_descriptor.project_count)
    else:
        # No confirmed per-project count is persisted; never report a fabricated success.
        done, total = 0, None
    error = {"code": run.error_code, "detail": run.error_detail} if run.error_code is not None else None
    return {
        "id": run.run_id,
        "origin": run.origin,
        "status": run.status,
        "created_at": run.created_at,
        "capture_started_at": run.capture_started_at,
        "capture_completed_at": run.capture_completed_at,
        "completed_at": run.completed_at,
        "set_id": run.set_id,
        "progress": {"projects_done": done, "projects_total": total},
        "error": error,
        "warnings": [],
    }


def set_payload(descriptor: SetDescriptor, protected_reasons: list[str]) -> dict[str, Any]:
    return {
        "id": descriptor.set_id,
        "run_id": descriptor.run_id,
        "origin": descriptor.origin,
        "captured_at": descriptor.captured_at,
        "completed_at": descriptor.completed_at,
        "byte_count": int(descriptor.byte_count),
        "project_count": int(descriptor.project_count),
        "active_project_count": int(descriptor.active_project_count),
        "manifest_sha256": descriptor.manifest_sha256,
        "usable": bool(descriptor.usable),
        "protected_reasons": list(protected_reasons),
        "cleanup_complete": True,
    }


def _find_descriptor(control: ControlStore, set_id: str) -> SetDescriptor | None:
    return next((item for item in retention._catalog_scan(control) if item.set_id == set_id), None)


def _descriptor(control: ControlStore, set_id: str) -> SetDescriptor:
    found = _find_descriptor(control, set_id)
    if found is None:
        raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份集合不存在", 404)
    return found


def _protection_map(control: ControlStore) -> dict[str, list[str]]:
    return {item.set_id: list(item.protected_reasons) for item in retention.build_candidates(control)}


def _active_and_last(control: ControlStore) -> tuple[RunView | None, RunView | None]:
    page = control.list_runs(page=1, limit=100)
    active = next((item for item in page.items if item.status not in _TERMINAL), None)
    last = next((item for item in page.items if item.status in _TERMINAL), None)
    return active, last


def _storage_summary(config: AppConfig, control: ControlStore) -> tuple[dict[str, Any], list[dict[str, str]]]:
    warnings: list[dict[str, str]] = []
    root = storage.backup_root(config)
    sets = retention._catalog_scan(control)
    retained = sum(item.byte_count for item in sets)
    manual = sum(item.byte_count for item in sets if item.origin == "manual")
    pinned_ids = {item.set_id for item in sets if control.is_pinned(item.set_id)}
    protection = sum(item.byte_count for item in sets if item.set_id in pinned_ids)
    staging = _tree_bytes(root / "staging") if (root / "staging").is_dir() else 0
    transport = _tree_bytes(root / "downloads") if (root / "downloads").is_dir() else 0
    pending = set(control.pending_tombstones())
    residual = 0
    residual_incomplete = False
    # Cleanup can move an ID between these independently read snapshots. Count it once.
    accounted_ids = {item.set_id for item in sets}
    for set_id in pending:
        if set_id in accounted_ids:
            continue
        measured, complete = _pending_tree_bytes(root / "sets" / set_id)
        accounted_ids.add(set_id)
        residual += measured
        if not complete:
            residual_incomplete = True
    for set_id, residual_bytes in control.positive_tombstone_residuals():
        if set_id not in accounted_ids and residual_bytes > 0:
            accounted_ids.add(set_id)
            residual += residual_bytes
    if residual_incomplete:
        warnings.append(
            {
                "code": "SYSTEM_BACKUP_RESIDUAL_UNKNOWN",
                "detail": "部分待回收残留无法完整测量，残留字节仅为已知下限。",
            }
        )
    free: int | None
    same_device: bool | None
    c6_reserve: int | None
    try:
        stats = os.statvfs(str(root))
        free = stats.f_bavail * stats.f_frsize
        same_device = os.stat(str(root)).st_dev == os.stat(os.path.dirname(config.db_path)).st_dev
    except OSError:
        free, same_device = None, None
        warnings.append({"code": "SYSTEM_BACKUP_STORAGE_UNKNOWN", "detail": "无法确认备份存储可用空间与同盘状态。"})
    try:
        from src.services import system_backup_service as engine

        c6_reserve = engine._protection_headroom(config)
    except Exception:  # noqa: BLE001 - unknown reserve is reported, never silently zero
        c6_reserve = None
        warnings.append({"code": "SYSTEM_BACKUP_RESERVE_UNKNOWN", "detail": "无法确认 C6 安全存储预留，容量判断受限。"})
    return (
        {
            "free_bytes": free,
            "same_device": same_device,
            "c6_reserve_bytes": c6_reserve,
            "retained_bytes": retained,
            "manual_bytes": manual,
            "protection_bytes": protection,
            "staging_bytes": staging,
            "transport_bytes": transport,
            "residual_bytes": residual,
        },
        warnings,
    )


def _tree_bytes(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
    return total


def _pending_tree_bytes(path: Path) -> tuple[int, bool]:
    """Measure one pending tombstone tree; flag any entry that cannot be fully measured."""
    try:
        root_info = path.lstat()
    except FileNotFoundError:
        return 0, True
    except OSError:
        return 0, False
    if not stat.S_ISDIR(root_info.st_mode):
        return 0, False
    total = 0
    complete = True

    def _on_walk_error(_error: OSError) -> None:
        nonlocal complete
        complete = False

    for current, dirs, files in os.walk(path, topdown=True, followlinks=False, onerror=_on_walk_error):
        for name in dirs:
            try:
                info = (Path(current) / name).lstat()
            except OSError:
                complete = False
                continue
            if not stat.S_ISDIR(info.st_mode):
                complete = False
        for name in files:
            try:
                info = (Path(current) / name).lstat()
            except OSError:
                complete = False
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
            else:
                complete = False
    return total, complete


def status_payload(
    config: AppConfig,
    control: ControlStore,
    *,
    host,
    observation: scheduler.LocalObservation,
) -> dict[str, Any]:
    policy_state = control.get_policy()
    last_due = control.get_last_due()
    claimed_today = last_due is not None and last_due.local_date == observation.local_date
    active, last = _active_and_last(control)
    active_set = _find_descriptor(control, active.set_id) if active is not None and active.set_id else None
    last_set = _find_descriptor(control, last.set_id) if last is not None and last.set_id else None
    clock_warning = None
    if last_due is not None and last_due.local_date > observation.local_date:
        clock_warning = (
            f"已记录的最近计划日期 {last_due.local_date} 晚于当前本地日期 {observation.local_date}；"
            "自动计划暂停，请校正时钟或手动执行备份。"
        )
    storage_summary, warnings = _storage_summary(config, control)
    if clock_warning is not None:
        warnings.append({"code": "SYSTEM_BACKUP_CLOCK_BEHIND", "detail": clock_warning})
    return {
        "available": bool(host is not None and host.available()),
        "busy": bool(host is not None and host.busy()),
        "active_run": run_payload(active, active_set) if active is not None else None,
        "next_due": scheduler.next_due(observation, policy_state.policy.schedule_time, claimed_today=claimed_today),
        "observed_zone": observation.zone,
        "offset_minutes": observation.offset_minutes,
        "clock_warning": clock_warning,
        "last_outcome": run_payload(last, last_set) if last is not None else None,
        "storage": storage_summary,
        "warnings": warnings,
    }


# --- verified package browsing --------------------------------------------


def open_verified(config: AppConfig, control: ControlStore, set_id: str) -> tuple[reader.PackageReader, SetDescriptor]:
    descriptor = _descriptor(control, set_id)
    directory = storage.set_directory(config, descriptor.set_id)
    package = reader.open_package(directory, expected_manifest_sha256=descriptor.manifest_sha256)
    return package, descriptor


def projects_page(package: reader.PackageReader, *, page: int, limit: int) -> dict[str, Any]:
    projects = package.list_projects()
    total = len(projects)
    start = (page - 1) * limit
    window = projects[start : start + limit]
    return {
        "items": [
            {
                "project_id": int(item.project_id),
                "name": item.name,
                "deleted": bool(item.deleted),
                "incarnation": item.incarnation,
                "records_count": int(item.records_count),
            }
            for item in window
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


def records_page(package: reader.PackageReader, project_id: int, *, page: int, limit: int) -> dict[str, Any]:
    result = package.record_page(project_id, page=page, limit=limit)
    return {
        "items": [item.info.model_dump() for item in result.items],
        "total": int(result.total),
        "page": int(result.page),
        "limit": int(result.limit),
    }


def project_incarnation(package: reader.PackageReader, project_id: int) -> str:
    for project in package.manifest.provenance.projects:
        if project.project_id == project_id:
            return project.incarnation
    raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份项目不存在", 404)


def record_detail(package: reader.PackageReader, project_id: int, record_id: str) -> dict[str, Any]:
    record = package.read_record(project_id, record_id)
    if record.info.id != record_id:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份记录绑定不一致", 422)
    column_widths: dict[str, Any] = {}
    if record.column_widths_json:
        try:
            value = json.loads(record.column_widths_json)
        except ValueError as exc:
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份版式数据不合法", 422) from exc
        if isinstance(value, dict):
            column_widths = value
    return {
        "set_id": package.manifest.set_id,
        "project_id": int(project_id),
        "project_incarnation": project_incarnation(package, project_id),
        "record": record.info.model_dump(),
        "snapshot": record.design.to_dict(),
        "column_widths": column_widths,
    }


def original_descriptor(
    package: reader.PackageReader, project_id: int, record_id: str, kind: str
) -> reader.OriginalDescriptor:
    return package.original(project_id, record_id, kind)


def comparison_result(
    package: reader.PackageReader,
    project_id: int,
    *,
    before_id: str,
    after_id: str,
    form_id: int | None,
    category: str | None,
):
    return package.compare(project_id, before_id, after_id, form_id=form_id, category=category)


def report_bytes(
    package: reader.PackageReader,
    project_id: int,
    *,
    before_id: str,
    after_id: str,
    form_id: int | None,
    category: str | None,
    result_hash: str,
) -> bytes:
    from src.services.design_revision_report_service import render_revision_report

    result = comparison_result(
        package, project_id, before_id=before_id, after_id=after_id, form_id=form_id, category=category
    )
    if result.result_hash != result_hash:
        raise SystemBackupError(SYSTEM_BACKUP_RESULT_CHANGED, "比较结果已变化，请重新查看后再下载修订说明", 409)
    return render_revision_report(result)


# --- bounded streaming original -------------------------------------------


def original_stream(descriptor: reader.OriginalDescriptor) -> Iterator[bytes]:
    """Yield verified original bytes in bounded chunks; verify+close in ``finally``."""
    stream = descriptor.open()
    try:
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                break
            yield chunk
    finally:
        stream.close()


# --- transport spool ------------------------------------------------------


def _member_stream(directory: Path, entry: manifest_module.ManifestEntry) -> Iterator[bytes]:
    """Stream one declared member by logical name, no-follow, exact size+hash; never returns bytes."""
    current = os.open(os.path.abspath(directory), os.O_RDONLY | _O_DIRECTORY)
    try:
        parts = entry.logical_name.split("/")
        for component in parts[:-1]:
            child = os.open(component, os.O_RDONLY | _O_DIRECTORY | _NOFOLLOW, dir_fd=current)
            os.close(current)
            current = child
        info = os.stat(parts[-1], dir_fd=current, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != entry.byte_count:
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份成员校验失败", 422)
        descriptor = os.open(
            parts[-1], os.O_RDONLY | _NOFOLLOW | _BINARY | getattr(os, "O_NONBLOCK", 0), dir_fd=current
        )
    except OSError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份成员缺失或不可读", 422) from exc
    finally:
        os.close(current)
    digest = hashlib.sha256()
    total = 0
    try:
        while True:
            chunk = os.read(descriptor, _CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > entry.byte_count:
                raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份成员超出声明大小", 422)
            digest.update(chunk)
            yield chunk
    finally:
        os.close(descriptor)
    if total != entry.byte_count or digest.hexdigest() != entry.sha256:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份成员校验失败", 422)


def _device_id(path: Path) -> int:
    """Device id of an existing path; an unconfirmable identity is an error, not False."""
    return os.stat(os.path.abspath(path)).st_dev


def _transport_space_required(config: AppConfig, target_parent: Path, payload: int) -> int:
    """Bytes the target volume must have free before spooling ``payload`` (fails closed).

    Preserves the approved floor (1GiB) plus, when the spool shares the live DB device,
    ``2 * unused C6 protection headroom`` (read-only; never a ledger write) plus the
    bounded immediate output. A different, device-proved target needs only floor+output.
    Unknown device identity, missing/broken accounting rows and OS errors raise the fixed
    507 ``SYSTEM_BACKUP_STORAGE_FULL``; they never silently drop the reserve requirement.
    """
    from src.services import system_backup_service as engine

    try:
        same_device = _device_id(target_parent) == _device_id(Path(config.db_path).parent)
    except OSError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "无法确认下载暂存空间", 507) from exc
    reserve = 0
    if same_device:
        try:
            reserve = 2 * engine._protection_headroom(config)
        except SystemBackupError as exc:
            raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "无法确认下载暂存空间", 507) from exc
    return (1 << 30) + reserve + payload


def _check_transport_space(config: AppConfig, target_parent: Path, payload: int) -> None:
    try:
        stats = os.statvfs(str(target_parent))
        free = stats.f_bavail * stats.f_frsize
    except OSError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "无法确认下载暂存空间", 507) from exc
    if free < _transport_space_required(config, target_parent, payload):
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "下载暂存空间不足", 507)


def spool_transport(config: AppConfig, package: reader.PackageReader, transport_id: str) -> Path:
    """Spool the pinned sealed set into one owned private ZIP; return the temp path.

    The caller holds ``package`` (the read lease) through generation AND streaming, so a
    concurrent set removal can never win. ZIP_STORED keeps memory bounded; each member is
    streamed in <=1MiB chunks. A failure removes only this transport's own temp file.
    """
    root = storage.backup_root(config)
    directory = storage.download_directory(config, transport_id)
    payload = sum(entry.byte_count for entry in package.manifest.entries) + (
        (Path(package.directory) / "manifest.json").stat().st_size
    )

    limit = MAX_SET_BYTES + TRANSPORT_OVERHEAD_BYTES
    if payload > limit:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份包超出传输上限", 507)
    # The download directory does not exist yet; validate the parent volume (floor + C6
    # reserve + payload) before allocation, create the owned spool directory, then re-check
    # the exact spool parent against the same admission rule before opening the file.
    _check_transport_space(config, root / "downloads", payload)
    try:
        os.mkdir(directory, 0o700)
    except FileExistsError:
        pass
    except OSError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "无法建立下载暂存目录", 507) from exc
    _check_transport_space(config, directory, payload)
    target = directory / "set.zip"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
    descriptor = os.open(target, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as sink, zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED) as archive:
            manifest_path = Path(package.directory) / "manifest.json"
            with archive.open("manifest.json", "w", force_zip64=True) as member:
                with open(manifest_path, "rb") as source:
                    for chunk in iter(lambda: source.read(_CHUNK), b""):
                        member.write(chunk)
            for entry in package.manifest.entries:
                with archive.open(entry.logical_name, "w", force_zip64=True) as member:
                    for chunk in _member_stream(Path(package.directory), entry):
                        member.write(chunk)
            sink.flush()
            os.fsync(sink.fileno())
            size = sink.tell()
    except BaseException:
        try:
            os.unlink(target)
        except OSError:
            pass
        raise
    if not 0 < size <= limit:
        try:
            os.unlink(target)
        except OSError:
            pass
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份包大小超出传输上限", 507)
    return target


def stream_spool(target: Path, package: reader.PackageReader) -> Iterator[bytes]:
    """Yield the spooled ZIP in bounded chunks; always release the pin and owned temp."""
    try:
        descriptor = os.open(target, os.O_RDONLY | _NOFOLLOW | _BINARY)
        try:
            while True:
                chunk = os.read(descriptor, _CHUNK)
                if not chunk:
                    break
                yield chunk
        finally:
            os.close(descriptor)
    finally:
        try:
            package.close()
        finally:
            try:
                os.unlink(target)
                os.rmdir(target.parent)
            except OSError:
                pass


def cleanup_transport(target: Path) -> None:
    """Best-effort removal of one owned transport temp (failure leaves it for the caller)."""
    try:
        os.unlink(target)
    except OSError:
        pass
    try:
        os.rmdir(target.parent)
    except OSError:
        pass


# --- policy preview -------------------------------------------------------


@dataclass(frozen=True)
class _StoredPolicyPreview:
    actor_user_id: int
    actor_username: str
    auth_version: int
    expected_generation: int
    policy_body: dict[str, Any]
    payload: dict[str, Any]
    created: float
    recovery_epoch: str | None = None


def _policy_material(
    actor: Principal, expected_generation: int, policy_body: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    return {
        "operation": "policy",
        "actor_user_id": actor.user_id,
        "actor_username": actor.username,
        "auth_version": actor.auth_version,
        "expected_generation": expected_generation,
        "policy": policy_body,
        "selection": payload,
    }


def _policy_hash(
    actor: Principal, expected_generation: int, policy_body: dict[str, Any], payload: dict[str, Any]
) -> str:
    encoded = json.dumps(
        _policy_material(actor, expected_generation, policy_body, payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def reset_policy_previews() -> None:
    with _POLICY_LOCK:
        _POLICY_PREVIEWS.clear()


def _cleanup_projection(control: ControlStore, policy_body: dict[str, Any], moment: datetime) -> dict[str, Any]:
    from src.services.system_backup_retention import CleanupPolicy

    policy = CleanupPolicy(
        age_enabled=policy_body["age"]["enabled"],
        age_days=policy_body["age"]["days"],
        size_enabled=policy_body["size"]["enabled"],
        size_bytes=policy_body["size"]["bytes"],
    )
    candidates = retention.build_candidates(control)
    eligible, protected, warnings = retention.select_eligible(candidates, policy, now=moment)
    rows = len(eligible) + len(protected)
    if rows > retention.MAX_PREVIEW_ROWS:
        raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_LIMIT, "清理预览条目过多，请先手动删除或调整策略", 413)
    encoded = json.dumps(
        {"eligible": len(eligible), "protected": len(protected)}, sort_keys=True, separators=(",", ":")
    ).encode()
    if len(encoded) > retention.MAX_PREVIEW_BYTES:
        raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_LIMIT, "清理预览过大", 413)
    return {
        "eligible": len(eligible),
        "protected": len(protected),
        "eligible_bytes": sum(item.byte_count for item in eligible),
        "projected_retained_bytes": retention.projected_retained_bytes(candidates, eligible),
        "warnings": list(warnings),
    }


def _control_policy(policy_body: dict[str, Any]):
    from src.services.system_backup_control import Policy

    return Policy(
        schedule_enabled=policy_body["schedule"]["enabled"],
        schedule_time=policy_body["schedule"]["time"],
        age_enabled=policy_body["age"]["enabled"],
        age_days=policy_body["age"]["days"],
        size_enabled=policy_body["size"]["enabled"],
        size_bytes=policy_body["size"]["bytes"],
    )


def build_policy_preview(
    control: ControlStore,
    *,
    actor: Principal,
    expected_generation: int,
    policy_body: dict[str, Any],
    clock=time.time,
    moment: datetime | None = None,
) -> dict[str, Any]:
    recovery_epoch = control.recovery_epoch()
    # Validate through A's own policy dataclass so invalid input is refused consistently.
    _control_policy(policy_body).validate()
    current = control.get_policy()
    if current.generation != expected_generation:
        raise SystemBackupError(SYSTEM_BACKUP_STALE_STATE, "备份策略已变化，请重新获取后再预览", 409)
    cleanup = _cleanup_projection(control, policy_body, moment or datetime.now(timezone.utc))
    payload = {"current_generation": current.generation, "cleanup": cleanup}
    digest = _policy_hash(actor, expected_generation, policy_body, payload)
    preview_id = os.urandom(16).hex()
    created = clock()
    with _POLICY_LOCK:
        _POLICY_PREVIEWS[preview_id] = _StoredPolicyPreview(
            actor_user_id=actor.user_id,
            actor_username=actor.username,
            auth_version=actor.auth_version,
            expected_generation=expected_generation,
            policy_body=policy_body,
            payload=payload,
            created=created,
            recovery_epoch=recovery_epoch,
        )
        if len(_POLICY_PREVIEWS) > 64:
            for key in sorted(_POLICY_PREVIEWS, key=lambda item: _POLICY_PREVIEWS[item].created)[:-64]:
                _POLICY_PREVIEWS.pop(key, None)
    expires = datetime.fromtimestamp(created + _POLICY_TTL_SECONDS, tz=timezone.utc)
    return {
        "preview_id": preview_id,
        "preview_hash": digest,
        "expires_at": expires.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "current_generation": current.generation,
        "policy": policy_body,
        "cleanup": cleanup,
    }


def consume_policy_preview(
    control: ControlStore,
    *,
    actor: Principal,
    preview_id: str,
    preview_hash: str,
    expected_generation: int,
    policy_body: dict[str, Any],
    clock=time.time,
) -> Any:
    """Recheck every binding then CAS-save the policy; returns the new policy state."""
    with _POLICY_LOCK:
        stored = _POLICY_PREVIEWS.get(preview_id)
    if stored is None:
        raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_EXPIRED, "策略预览已过期，请重新生成", 409)
    if clock() - stored.created > _POLICY_TTL_SECONDS:
        with _POLICY_LOCK:
            _POLICY_PREVIEWS.pop(preview_id, None)
        raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_EXPIRED, "策略预览已过期，请重新生成", 409)
    if (
        stored.actor_user_id != actor.user_id
        or stored.actor_username != actor.username
        or stored.auth_version != actor.auth_version
        or stored.expected_generation != expected_generation
        or stored.policy_body != policy_body
    ):
        raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_MISMATCH, "策略预览与提交内容不一致，请重新生成", 409)
    digest = _policy_hash(actor, expected_generation, stored.policy_body, stored.payload)
    if digest != preview_hash:
        raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_MISMATCH, "策略预览校验失败，请重新生成", 409)
    if control.recovery_epoch() != stored.recovery_epoch:
        raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_MISMATCH, "策略预览与当前状态不一致，请重新生成", 409)
    if control.get_policy().generation != expected_generation:
        raise SystemBackupError(SYSTEM_BACKUP_STALE_STATE, "备份策略已变化，请重新获取后再保存", 409)
    saved = control.save_policy(expected_generation=expected_generation, policy=_control_policy(policy_body))
    with _POLICY_LOCK:
        _POLICY_PREVIEWS.pop(preview_id, None)
    return saved
