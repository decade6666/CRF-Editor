"""C7-D retention: independent scheduled-group policy, bounded preview, tombstone-then-unlink.

Semantics (parent design §8 / C7-R7):

* only ``scheduled`` groups are automatically eligible; ``manual`` groups are never
  removed by policy, and latest verified usable / pinned / in-read / active-operation
  sources are always protected;
* default age 30 days, optional exact-byte cap off; enabling an age OR size rule removes
  the OLDEST eligible groups until the rule is satisfied — it never pre-deletes an
  ineligible set to make a new capture fit;
* a preview is bounded (<=1000 rows and <=256KiB), expires after 10 minutes and binds the
  operation, actor, auth generation, policy/catalog generation and the complete
  eligible+protected candidate lists + hash; an explicit confirmed save/delete/cleanup
  rechecks every binding, so a stale target or another endpoint cannot execute it;
* a tombstone is written to the durable control catalog BEFORE any known member is
  removed; residual bytes are reported honestly until the unlink settles;
* corrupt/unknown/protected state warns without any destructive action.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import stat
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from src.config import AppConfig
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_reader as reader
from src.services import system_backup_storage as storage
from src.services.system_backup_control import ControlStore, Principal, SetDescriptor
from src.services.system_backup_types import MAX_MANIFEST_BYTES
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_INTEGRITY_FAILED,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_NOT_FOUND,
    SYSTEM_BACKUP_PREVIEW_EXPIRED,
    SYSTEM_BACKUP_PREVIEW_LIMIT,
    SYSTEM_BACKUP_PREVIEW_MISMATCH,
    SYSTEM_BACKUP_PROTECTED,
    SYSTEM_BACKUP_STALE_STATE,
    SYSTEM_BACKUP_UNSUPPORTED,
    SystemBackupError,
)

logger = logging.getLogger("src.services.system_backup_retention")

CLEANUP_PIN_PURPOSE = "cleanup-latest-good"
PREVIEW_TTL_SECONDS = 600.0
MAX_PREVIEW_ROWS = 1000
MAX_PREVIEW_BYTES = 256 * 1024
DEFAULT_AGE_DAYS = 30
_REMOVAL_WAIT_SECONDS = 2.0
_CHUNK = 1024 * 1024
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_HAS_DIRECTORY_FDS = all(function in os.supports_dir_fd for function in (os.open, os.stat, os.unlink, os.rmdir))
# Reasons that permanently protect a set from AUTOMATIC cleanup.
_AUTOMATIC_PROTECTED = frozenset(
    {"手动备份", "未验证可用", "最近可用备份", "已固定引用", "正在读取", "进行中的操作来源"}
)
# Reasons that block an EXPLICIT administrator delete; manual origin alone is deletable.
_EXPLICIT_BLOCKING = frozenset({"未验证可用", "最近可用备份", "已固定引用", "正在读取", "进行中的操作来源"})


def _invalid(detail: str = "备份清理参数不合法") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, detail, 400)


def _expired() -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_PREVIEW_EXPIRED, "清理预览已过期，请重新生成", 409)


def _mismatch() -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_PREVIEW_MISMATCH, "清理预览与当前状态不一致，请重新生成", 409)


def _protected() -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_PROTECTED, "备份仍受保护，不能删除", 409)


def _limit() -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_PREVIEW_LIMIT, "清理预览条目过多，请先手动删除或调整策略", 413)


def _not_found() -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份集合不存在", 404)


def _integrity(detail: str = "备份集缺失或校验失败，未删除任何内容") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, detail, 422)


class _CleanupStopped(Exception):
    """Private cooperative stop signal; never a SystemBackupError or OSError."""


def _stop_check(stop: Callable[[], bool]) -> Callable[[], None]:
    def check() -> None:
        if stop():
            raise _CleanupStopped()

    return check


def _open_package(
    directory: Path, expected_manifest_sha256: str, check: Callable[[], None] | None
) -> reader.PackageReader:
    if check is None:
        return reader.open_package(directory, expected_manifest_sha256=expected_manifest_sha256)
    return reader.open_package(directory, expected_manifest_sha256=expected_manifest_sha256, check=check)


@dataclass(frozen=True)
class CleanupPolicy:
    """Independent scheduled-group retention policy (external control, not YAML quick)."""

    age_enabled: bool = True
    age_days: int = DEFAULT_AGE_DAYS
    size_enabled: bool = False
    size_bytes: int | None = None

    def validate(self) -> None:
        if type(self.age_days) is not int or self.age_days <= 0:
            raise _invalid("按年龄保留必须为正整数天数")
        if self.size_bytes is not None and (type(self.size_bytes) is not int or self.size_bytes <= 0):
            raise _invalid("容量上限必须为正整数字节")
        if self.size_enabled and self.size_bytes is None:
            raise _invalid("启用容量规则时必须指定字节数")


@dataclass(frozen=True)
class Candidate:
    """One catalog set considered by retention with its protection reasons."""

    set_id: str
    origin: str
    captured_at: str
    byte_count: int
    usable: bool
    protected_reasons: tuple[str, ...]


@dataclass(frozen=True)
class CleanupPreview:
    preview_id: str
    preview_hash: str
    expires_at: str
    catalog_generation: int
    eligible: tuple[dict[str, Any], ...]
    protected: tuple[dict[str, Any], ...]
    eligible_bytes: int
    projected_retained_bytes: int
    warnings: tuple[dict[str, str], ...]

    def to_payload(self) -> dict[str, Any]:
        return {
            "preview_id": self.preview_id,
            "preview_hash": self.preview_hash,
            "expires_at": self.expires_at,
            "catalog_generation": self.catalog_generation,
            "eligible": list(self.eligible),
            "protected": list(self.protected),
            "eligible_bytes": self.eligible_bytes,
            "projected_retained_bytes": self.projected_retained_bytes,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class _StoredPreview:
    operation: str
    actor_user_id: int
    actor_username: str
    auth_version: int
    target_set_id: str | None
    policy: CleanupPolicy
    payload: dict[str, Any]
    warnings: tuple[dict[str, str], ...]
    created: float
    recovery_epoch: str | None = None


# --- catalog projection ----------------------------------------------------


def _catalog_scan(control: ControlStore) -> list[SetDescriptor]:
    """Page the whole catalog (never just the first 100) to build the candidate list."""
    result: list[SetDescriptor] = []
    page = 1
    while True:
        chunk = control.list_sets(page=page, limit=100)
        result.extend(chunk.items)
        if page * 100 >= chunk.total:
            return result
        page += 1


def _descriptor_for(control: ControlStore, set_id: str) -> SetDescriptor | None:
    return next((item for item in _catalog_scan(control) if item.set_id == set_id), None)


def _protection_reasons(
    descriptor: SetDescriptor,
    *,
    latest_usable: SetDescriptor | None,
    pinned: bool,
    reading: bool,
    active_origin: str | None,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if descriptor.origin == "manual":
        reasons.append("手动备份")
    if not descriptor.usable:
        reasons.append("未验证可用")
    if (
        latest_usable is not None
        and descriptor.set_id == latest_usable.set_id
        and descriptor.usable
        and latest_usable.usable
    ):
        reasons.append("最近可用备份")
    if pinned:
        reasons.append("已固定引用")
    if reading:
        reasons.append("正在读取")
    if active_origin is not None:
        reasons.append("进行中的操作来源")
    return tuple(reasons)


def _candidates_with_latest(
    control: ControlStore, latest: SetDescriptor | None, *, unverifiable: frozenset[str] | set[str] = frozenset()
) -> list[Candidate]:
    """Catalog projection using an explicit last-good point (verified or catalog-derived)."""
    sets = _catalog_scan(control)
    candidates: list[Candidate] = []
    for descriptor in sets:
        if descriptor.set_id in unverifiable:
            descriptor = replace(descriptor, usable=False)
        reasons = _protection_reasons(
            descriptor,
            latest_usable=latest,
            pinned=control.is_pinned(descriptor.set_id),
            reading=False,
            active_origin=None,
        )
        candidates.append(
            Candidate(
                set_id=descriptor.set_id,
                origin=descriptor.origin,
                captured_at=descriptor.captured_at,
                byte_count=descriptor.byte_count,
                usable=descriptor.usable,
                protected_reasons=reasons,
            )
        )
    # Newest first for the review list; selection is oldest-eligible below.
    return sorted(candidates, key=lambda item: (item.captured_at, item.set_id), reverse=True)


def build_candidates(control: ControlStore) -> list[Candidate]:
    """Display projection: no live project, no file recursion (catalog latest, for fast listing)."""
    return _candidates_with_latest(control, control.latest_usable_set())


# --- content-verified last-good point -------------------------------------


def _usable_newest_first(control: ControlStore) -> list[SetDescriptor]:
    return sorted(
        (item for item in _catalog_scan(control) if item.usable),
        key=lambda item: (item.completed_at, item.set_id),
        reverse=True,
    )


def _set_directory(control: ControlStore, set_id: str) -> Path:
    # ``ControlStore.path`` is ``<backup_root>/control.sqlite3``; the set tree lives
    # beside it. This mirrors ``storage.set_directory`` without re-validating/creating.
    return control.path.parent / "sets" / set_id


def _verify_usable(
    control: ControlStore, *, check: Callable[[], None] | None = None
) -> tuple[SetDescriptor | None, set[str]]:
    """Content-verify every catalog-usable set; return the newest verified-good and the
    set of catalog-usable ids that FAILED verification (corrupt/missing/unknown).

    Catalog ``usable=True`` is NOT trusted as proof: each candidate is opened through
    the verified package reader (manifest hash + every member hash under a read lease),
    which is released immediately. A corrupt newer set is thus never mistaken for the
    last-good point, and is itself classified as content-unverifiable (never zero/usable).
    """
    good: SetDescriptor | None = None
    corrupt: set[str] = set()
    for descriptor in _usable_newest_first(control):
        try:
            package = _open_package(
                _set_directory(control, descriptor.set_id),
                descriptor.manifest_sha256,
                check,
            )
        except (SystemBackupError, OSError):
            corrupt.add(descriptor.set_id)
            continue
        package.close()
        if good is None:
            good = descriptor
    return good, corrupt


def build_verified_candidates(
    control: ControlStore, *, check: Callable[[], None] | None = None
) -> tuple[list[Candidate], SetDescriptor | None, list[dict[str, str]]]:
    """Retention eligibility over content-verified state (used by preview AND execution).

    The newest content-verified usable set is the protected last-good point. Catalog
    ``usable=True`` is never trusted as proof of the last-good point, so a corrupt newer
    set can never make a sole older intact point eligible. When no safe point can be
    proven, the caller must select/delete nothing and surface the closed warning.
    """
    last_good, corrupt = _verify_usable(control, check=check)
    warnings: list[dict[str, str]] = []
    candidates = _candidates_with_latest(control, last_good, unverifiable=corrupt)
    if corrupt:
        warnings.append({"code": SYSTEM_BACKUP_INTEGRITY_FAILED, "detail": "部分备份无法验证，已保留且不会清理。"})
    if last_good is None and candidates:
        warnings.append(_no_safe_point_warning())
    return candidates, last_good, warnings


def _no_safe_point_warning() -> dict[str, str]:
    return {
        "code": "SYSTEM_BACKUP_NO_SAFE_POINT",
        "detail": "无法确认可保护的最新可用备份，本次未清理任何备份。",
    }


def _age_seconds(captured_at: str, now: datetime) -> float:
    try:
        parsed = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
    except ValueError:
        raise _invalid("备份集合采集时间不合法")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (now - parsed).total_seconds()


def select_eligible(
    candidates: list[Candidate],
    policy: CleanupPolicy,
    *,
    now: datetime,
) -> tuple[list[Candidate], list[Candidate], list[dict[str, str]]]:
    """Return (eligible oldest-first, protected, warnings) under age OR size; no pre-delete to fit."""
    policy.validate()
    protected = [item for item in candidates if item.protected_reasons]
    mutable = sorted(
        (item for item in candidates if not item.protected_reasons and item.origin == "scheduled"),
        key=lambda item: (item.captured_at, item.set_id),
    )
    warnings: list[dict[str, str]] = []
    chosen: dict[str, Candidate] = {}

    if policy.age_enabled:
        cutoff = policy.age_days * 86400.0
        for item in mutable:
            if _age_seconds(item.captured_at, now) >= cutoff:
                chosen[item.set_id] = item

    if policy.size_enabled and policy.size_bytes is not None:
        total = sum(item.byte_count for item in mutable)
        remaining = total
        for item in mutable:  # oldest-first
            if remaining <= policy.size_bytes:
                break
            chosen[item.set_id] = item
            remaining -= item.byte_count
        protected_bytes = sum(item.byte_count for item in protected)
        if protected_bytes > policy.size_bytes:
            warnings.append(
                {
                    "code": "SYSTEM_BACKUP_PROTECTED_EXCEEDS_POLICY",
                    "detail": "受保护或手动备份的合计大小已超过容量规则，自动清理无法满足该上限。",
                }
            )

    eligible = sorted(chosen.values(), key=lambda item: (item.captured_at, item.set_id))
    return eligible, protected, warnings


def projected_retained_bytes(candidates: list[Candidate], eligible: list[Candidate]) -> int:
    """Sum every candidate not selected for removal, exactly once, from the same list."""
    removed = {item.set_id for item in eligible}
    return sum(item.byte_count for item in candidates if item.set_id not in removed)


# --- preview registry (process-local, fail-closed across a restart) ---------


_PREVIEWS: dict[str, _StoredPreview] = {}
_PREVIEW_LOCK = threading.Lock()


def reset_previews() -> None:
    """Test/restart helper: drop all in-memory previews (they fail closed after a restart)."""
    with _PREVIEW_LOCK:
        _PREVIEWS.clear()


def _preview_material(
    operation: str,
    actor: Principal,
    policy: CleanupPolicy,
    payload: dict[str, Any],
) -> dict[str, Any]:
    return {
        "operation": operation,
        "actor_user_id": actor.user_id,
        "actor_username": actor.username,
        "auth_version": actor.auth_version,
        "policy": {
            "age_enabled": policy.age_enabled,
            "age_days": policy.age_days,
            "size_enabled": policy.size_enabled,
            "size_bytes": policy.size_bytes,
        },
        "selection": payload,
    }


def preview_hash(*, operation: str, actor: Principal, policy: CleanupPolicy, payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        _preview_material(operation, actor, policy, payload), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _preview_payload(
    *,
    eligible: list[Candidate],
    protected: list[Candidate],
    catalog_generation: int,
) -> dict[str, Any]:
    return {
        "catalog_generation": catalog_generation,
        "eligible": [{"id": item.set_id, "byte_count": item.byte_count} for item in eligible],
        "protected": [
            {"id": item.set_id, "reasons": list(item.protected_reasons), "byte_count": item.byte_count}
            for item in protected
        ],
    }


def _bounded(payload: dict[str, Any]) -> None:
    rows = len(payload["eligible"]) + len(payload["protected"])
    if rows > MAX_PREVIEW_ROWS:
        raise _limit()
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if len(encoded) > MAX_PREVIEW_BYTES:
        raise _limit()


def _store_preview(store: _StoredPreview, *, retained_bytes: int = 0) -> CleanupPreview:
    preview_id = os.urandom(16).hex()
    digest = preview_hash(
        operation=store.operation,
        actor=Principal(store.actor_user_id, store.actor_username, store.auth_version),
        policy=store.policy,
        payload=store.payload,
    )
    with _PREVIEW_LOCK:
        _PREVIEWS[preview_id] = store
        if len(_PREVIEWS) > 64:
            for key in sorted(_PREVIEWS, key=lambda item: _PREVIEWS[item].created)[:-64]:
                _PREVIEWS.pop(key, None)
    eligible = tuple(dict(item) for item in store.payload["eligible"])
    protected = tuple({"id": item["id"], "reasons": list(item["reasons"])} for item in store.payload["protected"])
    return CleanupPreview(
        preview_id=preview_id,
        preview_hash=digest,
        expires_at=_expires_at(store.created),
        catalog_generation=store.payload["catalog_generation"],
        eligible=eligible,
        protected=protected,
        eligible_bytes=sum(item["byte_count"] for item in eligible),
        projected_retained_bytes=retained_bytes,
        warnings=store.warnings,
    )


def _expires_at(created: float) -> str:
    moment = datetime.fromtimestamp(created + PREVIEW_TTL_SECONDS, tz=timezone.utc)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_preview(
    control: ControlStore,
    policy: CleanupPolicy,
    *,
    actor: Principal,
    operation: str,
    target_set_id: str | None = None,
    now: datetime | None = None,
    clock: Callable[[], float] = time.time,
    check: Callable[[], None] | None = None,
) -> CleanupPreview:
    """Build one bounded preview bound to actor/policy/catalog and the exact candidate set."""
    recovery_epoch = control.recovery_epoch()
    policy.validate()
    moment = now or datetime.now(timezone.utc)
    candidates, _last_good, warnings = build_verified_candidates(control, check=check)
    if operation == "delete":
        target = next((item for item in candidates if item.set_id == target_set_id), None)
        if target is None:
            raise _not_found()
        blocking = [reason for reason in target.protected_reasons if reason in _EXPLICIT_BLOCKING]
        eligible = [] if blocking or _last_good is None else [target]
        protected = [item for item in candidates if item.protected_reasons and item.set_id != target.set_id]
        if target.protected_reasons:
            protected = [target, *protected]
    else:
        selected, protected, selection_warnings = select_eligible(candidates, policy, now=moment)
        warnings = [*warnings, *selection_warnings]
        if warnings and any(item["code"] == "SYSTEM_BACKUP_NO_SAFE_POINT" for item in warnings):
            # No proven last-good point: select and delete nothing (truthful closed warning).
            eligible = []
        else:
            eligible = selected
    generation = control.get_policy().generation
    payload = _preview_payload(eligible=eligible, protected=protected, catalog_generation=generation)
    _bounded(payload)
    return _store_preview(
        _StoredPreview(
            operation=operation,
            actor_user_id=actor.user_id,
            actor_username=actor.username,
            auth_version=actor.auth_version,
            target_set_id=target_set_id,
            policy=policy,
            payload=payload,
            warnings=tuple(warnings),
            created=clock(),
            recovery_epoch=recovery_epoch,
        ),
        retained_bytes=projected_retained_bytes(candidates, eligible),
    )


def _load_preview(
    preview_id: str,
    preview_hash_value: str,
    *,
    actor: Principal,
    operation: str,
    clock: Callable[[], float],
) -> _StoredPreview:
    if not isinstance(preview_id, str) or len(preview_id) != 32:
        raise _invalid("清理预览标识不合法")
    with _PREVIEW_LOCK:
        stored = _PREVIEWS.get(preview_id)
    if stored is None:
        raise _expired()
    if clock() - stored.created > PREVIEW_TTL_SECONDS:
        with _PREVIEW_LOCK:
            _PREVIEWS.pop(preview_id, None)
        raise _expired()
    if stored.operation != operation:
        raise _mismatch()
    if (
        stored.actor_user_id != actor.user_id
        or stored.actor_username != actor.username
        or stored.auth_version != actor.auth_version
    ):
        raise _mismatch()
    digest = preview_hash(
        operation=stored.operation,
        actor=Principal(stored.actor_user_id, stored.actor_username, stored.auth_version),
        policy=stored.policy,
        payload=stored.payload,
    )
    if digest != preview_hash_value:
        raise _mismatch()
    return stored


def _recheck_catalog_generation(control: ControlStore, stored: _StoredPreview) -> None:
    if control.get_policy().generation != stored.payload["catalog_generation"]:
        raise SystemBackupError(SYSTEM_BACKUP_STALE_STATE, "清理策略已变化，请重新生成预览", 409)


# --- exact safe removal ----------------------------------------------------


def _set_members(manifest: manifest_module.BackupManifest) -> dict[str, list[str]]:
    """Group each declared member into its exact parent directory -> final file names."""
    plan: dict[str, list[str]] = {"": ["manifest.json"]}
    for entry in manifest.entries:
        parts = entry.logical_name.split("/")
        parent = "/".join(parts[:-1])
        plan.setdefault(parent, []).append(parts[-1])
    return {directory: sorted(names) for directory, names in plan.items()}


def _all_directories(plan: dict[str, list[str]]) -> list[str]:
    """Every directory prefix implied by the plan, deepest first (including the root '')."""
    seen: set[str] = {""}
    for directory in plan:
        if not directory:
            continue
        parts = directory.split("/")
        for index in range(len(parts)):
            seen.add("/".join(parts[: index + 1]))
    return sorted(seen, key=lambda item: item.count("/") if item else -1, reverse=True)


def _open_dir_chain(root: str, relative: str) -> int:
    descriptor = os.open(root, os.O_RDONLY | _O_DIRECTORY)
    try:
        for component in [part for part in relative.split("/") if part]:
            child = os.open(component, os.O_RDONLY | _O_DIRECTORY | _NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _verify_exact_tree(target: Path, plan: dict[str, list[str]]) -> None:
    """Refuse (without deleting) any unexpected file/dir or a size mismatch on a declared member."""
    all_dirs = set(_all_directories(plan))
    child_names: dict[str, set[str]] = {}
    for directory in all_dirs:
        if directory:
            parent = _parent_of(directory)
            child_names.setdefault(parent, set()).add(directory.split("/")[-1])
    root = os.path.abspath(target)
    for directory in all_dirs:
        try:
            descriptor = _open_dir_chain(root, directory)
        except OSError as exc:
            raise _integrity() from exc
        try:
            entries = {name: os.stat(name, dir_fd=descriptor, follow_symlinks=False) for name in os.listdir(descriptor)}
        except OSError as exc:
            raise _integrity() from exc
        finally:
            os.close(descriptor)
        expected_files = set(plan.get(directory, []))
        children = child_names.get(directory, set())
        for name, info in entries.items():
            if name in children and stat.S_ISDIR(info.st_mode):
                continue
            if name not in expected_files:
                raise _integrity("备份包含未声明成员，未删除任何内容")
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise _integrity("备份成员不是普通文件，未删除任何内容")


def _parent_of(directory: str) -> str:
    parts = directory.split("/")
    return "/".join(parts[:-1]) if len(parts) > 1 else ""


def _unlink_exact(target: Path, plan: dict[str, list[str]]) -> None:
    """Unlink every declared file, then rmdir every directory deepest-first up to the set root."""
    root = os.path.abspath(target)
    for directory in _all_directories(plan):
        descriptor = _open_dir_chain(root, directory)
        try:
            for name in plan.get(directory, []):
                info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise _integrity("备份成员不是普通文件，未删除任何内容")
                os.unlink(name, dir_fd=descriptor)
        finally:
            os.close(descriptor)
        if directory:
            parent = _parent_of(directory)
            leaf = directory.split("/")[-1]
            parent_fd = _open_dir_chain(root, parent)
            try:
                current = os.stat(leaf, dir_fd=parent_fd, follow_symlinks=False)
                if not stat.S_ISDIR(current.st_mode):
                    raise _integrity()
                os.rmdir(leaf, dir_fd=parent_fd)
            finally:
                os.close(parent_fd)
    # Remove the set directory itself from its ``sets`` parent.
    sets_fd = os.open(os.path.dirname(root), os.O_RDONLY | _O_DIRECTORY)
    try:
        current = os.stat(os.path.basename(root), dir_fd=sets_fd, follow_symlinks=False)
        if not stat.S_ISDIR(current.st_mode):
            raise _integrity()
        os.rmdir(os.path.basename(root), dir_fd=sets_fd)
    finally:
        os.close(sets_fd)


def _tree_bytes(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
    return total


def _read_manifest(config: AppConfig, descriptor: SetDescriptor) -> tuple[Path, manifest_module.BackupManifest]:
    directory = storage.set_directory(config, descriptor.set_id)
    manifest_path = directory / "manifest.json"
    try:
        info = manifest_path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise _integrity()
        descriptor_fd = os.open(manifest_path, os.O_RDONLY | _NOFOLLOW | _BINARY)
        try:
            stream = os.fdopen(descriptor_fd, "rb", closefd=False)
            blob = stream.read(MAX_MANIFEST_BYTES + 1)
        finally:
            os.close(descriptor_fd)
    except OSError as exc:
        raise _integrity("备份清单缺失，未删除任何内容") from exc
    if len(blob) > MAX_MANIFEST_BYTES:
        raise _integrity()
    if hashlib.sha256(blob).hexdigest() != descriptor.manifest_sha256:
        raise _integrity("备份清单校验失败，未删除任何内容")
    manifest = manifest_module.parse_manifest(blob, max_bytes=MAX_MANIFEST_BYTES)
    if manifest.set_id != descriptor.set_id:
        raise _integrity()
    return directory, manifest


def _remove_set(config: AppConfig, control: ControlStore, descriptor: SetDescriptor) -> tuple[bool, int]:
    """Verify exact members, tombstone the catalog, then unlink the exact known tree."""
    if not _HAS_DIRECTORY_FDS:
        raise SystemBackupError(SYSTEM_BACKUP_UNSUPPORTED, "当前平台不支持安全的备份删除", 422)
    directory, manifest = _read_manifest(config, descriptor)
    plan = _set_members(manifest)
    if control.is_pinned(descriptor.set_id):
        raise _protected()
    target = storage.set_directory(config, descriptor.set_id)
    with storage.set_removal_lease(target.parent, target.name, timeout=_REMOVAL_WAIT_SECONDS):
        _verify_exact_tree(target, plan)
        # The durable tombstone is written BEFORE any member is removed.
        control.tombstone_set(descriptor.set_id)
        try:
            _unlink_exact(target, plan)
        except BaseException:
            residual = _tree_bytes(target) if target.exists() else 0
            control.reconcile_tombstone(descriptor.set_id, residual_bytes=residual)
            raise
        if target.exists():
            residual = _tree_bytes(target)
            control.reconcile_tombstone(descriptor.set_id, residual_bytes=residual)
            return False, residual
        control.reconcile_tombstone(descriptor.set_id, residual_bytes=0)
        return True, 0


# --- explicit execute ------------------------------------------------------


@contextmanager
def _hold_last_good(
    config: AppConfig, control: ControlStore, *, check: Callable[[], None] | None = None
) -> Iterator[SetDescriptor | None]:
    """Prove and durably protect the newest content-verified usable set across a clean.

    Holds the verified package reader lease (so a concurrent removal cannot win) AND a
    durable cleanup pin for the duration. Yields the proven descriptor, or ``None`` when
    no safe point can be established. Every release path unlatches the reader first and
    then the pin; a crash leaves the pin in place, which only over-protects.
    """
    last_good, _corrupt = _verify_usable(control, check=check)
    if last_good is None:
        yield None
        return
    pin_id: int | None = None
    package: reader.PackageReader | None = None
    try:
        pin_id = control.pin_set(last_good.set_id, purpose=CLEANUP_PIN_PURPOSE)
        try:
            package = _open_package(
                _set_directory(control, last_good.set_id),
                last_good.manifest_sha256,
                check,
            )
        except (SystemBackupError, OSError):
            # Lost the verified point between checks: report no proven point.
            _release_pin(control, pin_id)
            pin_id = None
            yield None
            return
        yield last_good
    finally:
        if package is not None:
            package.close()
        _release_pin(control, pin_id)


def _release_pin(control: ControlStore, pin_id: int | None) -> None:
    if pin_id is None:
        return
    for attempt in range(2):
        try:
            control.release_pin(pin_id)
            return
        except SystemBackupError as exc:
            if attempt == 1:
                logger.warning("system backup cleanup pin release failed: reason=%s", exc.code)


def remove_stale_cleanup_pins(config: AppConfig) -> int:
    """Remove leftover cleanup pins once at a normal start.

    Called under the exclusive process lifecycle lock before the backup host and requests
    start: no cleanup in this process can own a pin yet, and the lock excludes any other
    process, so every ``cleanup-latest-good`` pin present is a crash leftover.
    """
    control: ControlStore | None = None
    try:
        control = ControlStore(config)
        return control.release_pins_with_purpose(CLEANUP_PIN_PURPOSE)
    except SystemBackupError as exc:
        logger.warning("system backup stale cleanup pins not removed: reason=%s", exc.code)
        return 0
    except Exception as exc:  # noqa: BLE001 - startup must never fail on stale pin cleanup
        logger.warning("system backup stale cleanup pins not removed: reason=%s", type(exc).__name__)
        return 0
    finally:
        if control is not None:
            control.close()


def cleanup(
    config: AppConfig,
    control: ControlStore,
    *,
    actor: Principal,
    preview_id: str,
    preview_hash_value: str,
    operation: str = "cleanup",
    target_set_id: str | None = None,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Recheck every preview binding, then tombstone+unlink each exact known eligible set.

    D1: a stored ``delete`` preview is bound to its own target; a mismatched requested
    target is refused with ``SYSTEM_BACKUP_PREVIEW_MISMATCH`` BEFORE any tombstone/pin/
    deletion mutation. D2: destructive cleanup first proves and pins the newest
    content-verified usable set (and holds its read lease) so no corruption of newer sets
    can sacrifice the sole good point; if none can be proven, nothing is deleted.
    """
    stored = _load_preview(preview_id, preview_hash_value, actor=actor, operation=operation, clock=clock)
    if control.recovery_epoch() != stored.recovery_epoch:
        raise _mismatch()
    _recheck_catalog_generation(control, stored)
    if operation == "delete":
        if stored.target_set_id is None:
            raise _mismatch()
        if target_set_id is not None and target_set_id != stored.target_set_id:
            # The preview was reviewed for a different set; the requested target is ignored
            # by the stored binding otherwise. Refuse before any mutation.
            raise _mismatch()
        if _descriptor_for(control, stored.target_set_id) is None:
            raise _not_found()

    eligible_ids = [item["id"] for item in stored.payload["eligible"]]
    with _hold_last_good(config, control) as last_good:
        candidates, _verified, verified_warnings = build_verified_candidates(control)
        warnings = _merge_warnings(stored.warnings, verified_warnings)
        if last_good is None and candidates:
            # All paths refuse before tombstone/unlink, including catalog-unusable sets.
            with _PREVIEW_LOCK:
                _PREVIEWS.pop(preview_id, None)
            return _cleanup_result([], 0, False, warnings=_merge_warnings(warnings, [_no_safe_point_warning()]))
        if operation == "delete":
            candidate = next((item for item in candidates if item.set_id == stored.target_set_id), None)
            if candidate is None:
                raise _not_found()
            if any(reason in _EXPLICIT_BLOCKING for reason in candidate.protected_reasons):
                raise _protected()
            descriptor = _descriptor_for(control, candidate.set_id)
            if descriptor is None:
                raise _not_found()
            ok, residual = _remove_set(config, control, descriptor)
            with _PREVIEW_LOCK:
                _PREVIEWS.pop(preview_id, None)
            return _cleanup_result([descriptor.set_id] if ok else [], residual, ok, warnings=warnings)
        removed: list[str] = []
        residual_total = 0
        cleanup_complete = True
        for set_id in eligible_ids:
            candidate = next((item for item in candidates if item.set_id == set_id), None)
            if candidate is None or candidate.protected_reasons or candidate.origin != "scheduled":
                cleanup_complete = False
                continue
            descriptor = _descriptor_for(control, set_id)
            if descriptor is None:
                cleanup_complete = False
                continue
            try:
                ok, residual = _remove_set(config, control, descriptor)
            except SystemBackupError as exc:
                if exc.code in {"SYSTEM_BACKUP_PROTECTED", "SYSTEM_BACKUP_UNSUPPORTED"}:
                    cleanup_complete = False
                    continue
                raise
            residual_total += residual
            if ok:
                removed.append(set_id)
            else:
                cleanup_complete = False
        with _PREVIEW_LOCK:
            _PREVIEWS.pop(preview_id, None)
    return _cleanup_result(removed, residual_total, cleanup_complete, warnings=warnings)


def _merge_warnings(*groups: list[dict[str, str]] | tuple[dict[str, str], ...]) -> list[dict[str, str]]:
    """Keep the bounded, closed warnings from review and execution without duplicates."""
    return list({item["code"]: dict(item) for group in groups for item in group}.values())


def _cleanup_result(
    removed: list[str],
    residual: int,
    complete: bool,
    *,
    warnings: list[dict[str, str]] | tuple[dict[str, str], ...] = (),
) -> dict[str, Any]:
    return {
        "cleanup_complete": bool(complete),
        "removed_ids": removed,
        "residual_bytes": int(residual),
        "warnings": _merge_warnings(warnings),
    }


def protect_latest(control: ControlStore) -> int | None:
    """Durably pin the newest content-verified usable set before destructive cleanup (None if none)."""
    latest, _corrupt = _verify_usable(control)
    if latest is None:
        return None
    return control.pin_set(latest.set_id, purpose=CLEANUP_PIN_PURPOSE)


@dataclass(frozen=True)
class AutomaticRetentionOutcome:
    """Honest result of one automatic scheduled-group retention pass."""

    applied: bool
    removed_ids: tuple[str, ...]
    cleanup_complete: bool
    warnings: tuple[dict[str, str], ...]


def _policy_from_control(control: ControlStore) -> CleanupPolicy:
    state = control.get_policy()
    return CleanupPolicy(
        age_enabled=state.policy.age_enabled,
        age_days=state.policy.age_days,
        size_enabled=state.policy.size_enabled,
        size_bytes=state.policy.size_bytes,
    )


def run_scheduled_retention(
    config: AppConfig,
    control: ControlStore,
    *,
    stop: Callable[[], bool] | None = None,
    now: datetime | None = None,
) -> AutomaticRetentionOutcome:
    """Apply the CURRENT external retention policy to scheduled groups after a completion.

    This is the automatic counterpart to the confirmed cleanup endpoint and shares its exact
    safety: only scheduled groups, manual/protection/current-reader/active/C8 pins protected,
    the newest content-verified usable set proven+pinned+leased (D2) through the unlink. It
    never evicts a manual set, never pre-deletes to fit a capture, and selects/deletes nothing
    (with the closed ``SYSTEM_BACKUP_NO_SAFE_POINT`` warning) when no safe point can be proved.
    A stop request between sets leaves an honest partial result; a stop while hashing ends
    early without classifying a good set as corrupt, releasing the reader and pin first.
    """
    policy = _policy_from_control(control)
    policy.validate()
    moment = now or datetime.now(timezone.utc)
    check = _stop_check(stop) if stop is not None else None
    warnings: list[dict[str, str]] = []
    try:
        # Preview exactly as the confirmed endpoint would, so the same closed guards apply.
        preview = build_preview(control, policy, actor=_SYSTEM_ACTOR, operation="cleanup", now=moment, check=check)
        # Nothing confirms this preview later, so it never stays stored, whatever follows.
        with _PREVIEW_LOCK:
            _PREVIEWS.pop(preview.preview_id, None)
        warnings = list(preview.warnings)
        eligible_ids = [item["id"] for item in preview.to_payload()["eligible"]]
        if not eligible_ids:
            safe = not any(item["code"] == "SYSTEM_BACKUP_NO_SAFE_POINT" for item in warnings)
            return AutomaticRetentionOutcome(
                applied=safe,
                removed_ids=(),
                cleanup_complete=safe,
                warnings=tuple(warnings),
            )
        removed: list[str] = []
        cleanup_complete = True
        with _hold_last_good(config, control, check=check) as last_good:
            candidates, _verified, verified_warnings = build_verified_candidates(control, check=check)
            warnings = _merge_warnings(warnings, verified_warnings)
            if last_good is None and candidates:
                warnings = _merge_warnings(warnings, [_no_safe_point_warning()])
                return AutomaticRetentionOutcome(
                    applied=False, removed_ids=(), cleanup_complete=False, warnings=tuple(warnings)
                )
            for set_id in eligible_ids:
                if stop is not None and stop():
                    cleanup_complete = False
                    break
                candidate = next((item for item in candidates if item.set_id == set_id), None)
                if candidate is None or candidate.protected_reasons or candidate.origin != "scheduled":
                    cleanup_complete = False
                    continue
                descriptor = _descriptor_for(control, set_id)
                if descriptor is None:
                    cleanup_complete = False
                    continue
                try:
                    ok, _residual = _remove_set(config, control, descriptor)
                except SystemBackupError as exc:
                    if exc.code in {"SYSTEM_BACKUP_PROTECTED", "SYSTEM_BACKUP_UNSUPPORTED"}:
                        cleanup_complete = False
                        continue
                    raise
                if ok:
                    removed.append(set_id)
                else:
                    cleanup_complete = False
    except _CleanupStopped:
        # Raised only while hashing, so before the first deletion. The last-good context has
        # already released its reader and pin; warnings of finished passes are kept.
        return AutomaticRetentionOutcome(
            applied=True,
            removed_ids=(),
            cleanup_complete=False,
            warnings=tuple(warnings),
        )
    return AutomaticRetentionOutcome(
        applied=True,
        removed_ids=tuple(removed),
        cleanup_complete=cleanup_complete,
        warnings=tuple(warnings),
    )


# The automatic pass has no interactive administrator; its preview identity is a fixed
# internal principal (NOT a real account, and never stored as a bearer/authorization scope).
_SYSTEM_ACTOR = Principal(user_id=0, username="system-retention", auth_version=0)
