"""C8 slice 1a: recognise the leftovers of finished restore requests read-only.

Startup, the post-resume check and the generation provider's initial load use
``leftovers_recognised``. Only requests that own files are read, so the number of
earlier requests does not matter. Unfinished requests are the caller's business:
``inspect_installation`` reports them, and files they own are refused here. The
check changes no leftover and no control record, and never opens a leftover
database, which may be damaged after a crash.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import stat
from dataclasses import dataclass
from pathlib import Path

from src.config import AppConfig
from src.services import system_backup_storage as storage
from src.services import system_recovery_artifact_inventory as inventory_module
from src.services.system_backup_errors import SystemBackupError
from src.services.system_recovery_artifact_projection import _member_reasons, project_recovery_artifact_metadata
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_generation import (
    MARKER_TEMP_PREFIX,
    InstallationMarker,
    _marker_payload,
    marker_path,
)
from src.services.system_recovery_protection import protection_artifact_paths
from src.services.system_recovery_service import _step_id
from src.services.system_recovery_storage import build_layout, fsync_directory
from src.services.system_recovery_types import (
    MAX_MARKER_BYTES,
    MAX_PROJECTION_PAGE,
    MAX_ROLLBACK_ATTEMPTS,
    RESOURCE_KINDS,
    GenerationSnapshot,
    PairRemoval,
    ProjectedArtifactEntry,
    RecoveryArtifactInventory,
    RecoveryArtifactMetadataProjection,
    SwitchIntent,
)

logger = logging.getLogger("src.services.system_recovery_retention")

_FINISHED_PHASES = frozenset({"completed", "rolled_back", "aborted_before_switch"})

# Phase of a finished request -> required label of its protection.
_PROTECTION_LABELS = {
    "completed": "metadata_verified_retained",
    "rolled_back": "metadata_verified_retained",
    "aborted_before_switch": "owned_incomplete",
}
_Member = tuple[str, str | None]
_MAIN_MEMBERS: frozenset[_Member] = frozenset((role, None) for role in RESOURCE_KINDS)
# A switch record names no companion; its step label does.
_PARK_LABELS: dict[_Member, str] = {
    ("database", None): "db-main-park",
    ("database", "-wal"): "dbwal-park",
    ("database", "-shm"): "dbshm-park",
    ("database", "-journal"): "dbjournal-park",
    ("logos", None): "logos-park",
    ("organization_logos", None): "organization_logos-park",
    ("history_objects", None): "history_objects-park",
}
_STAGED_COMPANION_LABELS: dict[_Member, str] = {
    ("database", "-wal"): "db-wal-restore-staged",
    ("database", "-shm"): "db-shm-restore-staged",
    ("database", "-journal"): "db-journal-restore-staged",
}


@dataclass(frozen=True)
class _Owner:
    request_id: str
    phase: str
    events: tuple[str, ...]
    switches: tuple[SwitchIntent, ...]


@dataclass(frozen=True)
class _State:
    projection: RecoveryArtifactMetadataProjection
    owners: tuple[_Owner, ...]
    marker_temps: tuple[bytes, ...]


def leftovers_recognised(config: AppConfig, snapshot: GenerationSnapshot) -> bool:
    """Return True only when every leftover belongs to a finished request or is our marker temp file."""
    try:
        state = _read_state(config)
        if state != _read_state(config):
            return False
    except (SystemRecoveryError, SystemBackupError, OSError, ValueError):
        return False
    projection = state.projection
    return (
        projection.snapshot == snapshot
        and projection.coverage == "complete"
        and projection.inventory.unknown_reserved_count == 0
        and all(_shape_valid(projected, projection.inventory) for projected in projection.entries)
        and all(_marker_temp_valid(raw, snapshot) for raw in state.marker_temps)
        and _owners_valid(state)
    )


def _read_state(config: AppConfig) -> _State:
    inventory = inventory_module.inventory_recovery_artifacts(config)
    control = SystemRecoveryControl(config)
    try:
        metadata = control.read_artifact_metadata()
        removals = tuple(control.list_pair_removals())
        owners = tuple(
            _Owner(
                request_id=row.request_id,
                phase=control.get_request(row.request_id).phase,
                events=tuple(entry.event_code for entry in control.list_journal(row.request_id).items),
                switches=control.list_switch_intents(row.request_id),
            )
            for row in metadata.protections.items
        )
    finally:
        control.close()
    inventory = _without_removed_entries(inventory, removals)
    return _State(
        projection=project_recovery_artifact_metadata(
            snapshot=metadata.snapshot,
            inventory=inventory,
            protections=metadata.protections,
            pairs=metadata.pairs,
            fences=metadata.fences,
        ),
        owners=owners,
        marker_temps=tuple(
            _read_marker_temp(marker_path(config).with_name(MARKER_TEMP_PREFIX + entry.token))
            for entry in inventory.entries
            if entry.role == "marker_temp"
        ),
    )


def _without_removed_entries(
    inventory: RecoveryArtifactInventory, removals: tuple[PairRemoval, ...]
) -> RecoveryArtifactInventory:
    if not removals:
        return inventory
    protection_ids = {row.protection_id for row in removals if row.protection_id is not None}
    request_ids = {row.request_id for row in removals}
    scopes_by_role = {role: scope for scope in inventory.scopes for role in scope.roles}
    kept = []
    for entry in inventory.entries:
        matches = (entry.kind == "protection" and entry.token in protection_ids) or (
            entry.kind in {"stage", "old"} and entry.token in request_ids
        )
        if not matches:
            kept.append(entry)
            continue
        scope = scopes_by_role.get(entry.role)
        if scope is not None and _member_reasons(entry, entry.role, scope) <= {"companion_present"}:
            continue
        kept.append(entry)
    entries = tuple(sorted(kept, key=inventory_module._entry_sort_key))
    return RecoveryArtifactInventory(
        status=inventory.status,
        scopes=inventory.scopes,
        entries=entries,
        unknown_reserved_count=inventory.unknown_reserved_count,
        digest=inventory_module._inventory_digest(
            inventory.status, inventory.scopes, entries, inventory.unknown_reserved_count
        ),
    )


def _read_marker_temp(path: Path) -> bytes:
    if stat.S_IMODE(os.lstat(path).st_mode) != 0o600:
        raise ValueError("marker temp mode")
    return storage.read_file_bounded(path, max_bytes=MAX_MARKER_BYTES)


def _marker_temp_valid(raw: bytes, snapshot: GenerationSnapshot) -> bool:
    """Accept the canonical marker of this installation, or any start of it."""

    def payload(counter: int) -> bytes:
        return _marker_payload(InstallationMarker(snapshot.installation_id, snapshot.control_id, counter))

    field = b'"fence_counter":'
    head = payload(1).partition(field)[0] + field
    if head.startswith(raw):
        return True
    rest = raw.removeprefix(head)
    digits = rest[: len(rest) - len(rest.lstrip(b"0123456789"))]
    if not digits:
        return False
    counter = int(digits)
    return 1 <= counter <= snapshot.counter + 1 and payload(counter).startswith(raw)


def _shape_valid(projected: ProjectedArtifactEntry, inventory: RecoveryArtifactInventory) -> bool:
    """Owner, type, links, device and name; which companions may exist is decided per owner."""
    entry = projected.entry
    if entry.kind == "protection":
        return projected.classification != "unknown"
    scope = next(scope for scope in inventory.scopes if entry.role in scope.roles)
    # A marker temp file must have the same shape as a database file.
    expected_role = "database" if entry.role == "marker_temp" else entry.role
    return _member_reasons(entry, expected_role, scope) <= {"companion_present"}


def _owners_valid(state: _State) -> bool:
    members: dict[tuple[str, str], set[_Member]] = {}
    for projected in state.projection.entries:
        entry = projected.entry
        if entry.kind in {"stage", "old"}:
            members.setdefault((entry.token, entry.kind), set()).add((entry.role, entry.companion))
    owner_ids = {owner.request_id for owner in state.owners}
    if any(request_id not in owner_ids for request_id, _kind in members):
        return False
    labels = {row.request_id: row.classification for row in state.projection.protections}
    return all(
        owner.phase in _PROTECTION_LABELS
        and labels[owner.request_id] == _PROTECTION_LABELS[owner.phase]
        and _members_valid(
            owner,
            stage=members.get((owner.request_id, "stage"), set()),
            old=members.get((owner.request_id, "old"), set()),
        )
        for owner in state.owners
    )


def _members_valid(owner: _Owner, *, stage: set[_Member], old: set[_Member]) -> bool:
    if owner.phase == "completed":
        parked = _verified_members(owner, "park_old", _PARK_LABELS)
        return not stage and old == parked and ("database", None) in parked
    if old:
        return False
    companions = stage - _MAIN_MEMBERS
    if owner.phase == "rolled_back":
        return stage >= _MAIN_MEMBERS and companions <= _verified_members(
            owner, "restore_staged", _STAGED_COMPANION_LABELS
        )
    return not companions and (not stage or "protection_verified" in owner.events)


def _verified_members(owner: _Owner, action: str, labels: dict[_Member, str]) -> set[_Member]:
    steps = {
        (member[0], _step_id(owner.request_id, label, attempt)): member
        for member, label in labels.items()
        for attempt in range(MAX_ROLLBACK_ATTEMPTS + 1)
    }
    return {
        steps[(record.resource_kind, record.step_id)]
        for record in owner.switches
        if record.action == action
        and record.result_code == "verified"
        and (record.resource_kind, record.step_id) in steps
    }


class _Stopped(Exception):
    pass


class _RowRefusal(Exception):
    def __init__(self, code: str, location: str = "row/row") -> None:
        super().__init__(code)
        self.code = code
        self.location = location


def _reason_code(exc: Exception) -> str:
    if isinstance(exc, _RowRefusal):
        return exc.code
    if isinstance(exc, (SystemRecoveryError, SystemBackupError)):
        return exc.code
    if isinstance(exc, sqlite3.Error):
        return "sqlite_error"
    if isinstance(exc, OSError):
        return "io_error"
    return "unexpected_error"


def _location_of(exc: Exception) -> str:
    return exc.location if isinstance(exc, _RowRefusal) else "row/row"


def _stop_requested(should_stop) -> bool:
    return should_stop is not None and bool(should_stop())


def _deletion_paths(config: AppConfig, layout, row: PairRemoval) -> tuple[tuple[Path, str, str], ...]:
    entries: list[tuple[Path, str, str]] = []
    if row.protection_id is not None:
        protection_paths = protection_artifact_paths(config, layout, row.protection_id)
        if len(protection_paths) != 8:
            raise _RowRefusal("protection_paths_invalid", "protection/row")
        locations = (
            "protection/manifest",
            "protection/database",
            "protection/database",
            "protection/database",
            "protection/database",
            "protection/logos",
            "protection/organization_logos",
            "protection/history_objects",
        )
        for index, path in enumerate(protection_paths):
            entries.append((path, "file" if index < 5 else "dir", locations[index]))
    for kind in ("stage", "old"):
        entries.append((layout.db.artifact_path(kind, row.request_id), "file", f"{kind}/database"))
        for companion in ("-wal", "-shm", "-journal"):
            entries.append(
                (
                    layout.db.artifact_path(kind, row.request_id, companion=companion),
                    "file",
                    f"{kind}/database",
                )
            )
        for role in ("logos", "organization_logos", "history_objects"):
            entries.append((layout.spec(role).artifact_path(kind, row.request_id), "dir", f"{kind}/{role}"))
    return tuple(entries)


def _inspect_path(path: Path, expected: str, location: str) -> str:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "absent"
    if stat.S_ISLNK(info.st_mode):
        raise _RowRefusal("path_symlink", location)
    if expected == "file":
        if not stat.S_ISREG(info.st_mode):
            raise _RowRefusal("path_wrong_type", location)
        if info.st_nlink != 1:
            raise _RowRefusal("path_hard_link", location)
        if info.st_uid != os.geteuid():
            raise _RowRefusal("path_foreign_owner", location)
        return "file"
    if not stat.S_ISDIR(info.st_mode):
        raise _RowRefusal("path_wrong_type", location)
    if info.st_uid != os.geteuid():
        raise _RowRefusal("path_foreign_owner", location)
    if not getattr(shutil.rmtree, "avoids_symlink_attacks", False):
        raise _RowRefusal("path_rmtree_unsafe", location)
    try:
        parent_info = os.lstat(path.parent)
    except FileNotFoundError as exc:
        raise _RowRefusal("path_parent_missing", location) from exc
    if not stat.S_ISDIR(parent_info.st_mode):
        raise _RowRefusal("path_parent_not_directory", location)
    if info.st_dev != parent_info.st_dev:
        raise _RowRefusal("path_cross_device", location)
    return "dir"


def _row_allowed(control: SystemRecoveryControl, row: PairRemoval) -> None:
    view = control.get_request(row.request_id)
    if view.phase not in _FINISHED_PHASES:
        raise _RowRefusal("request_not_finished")
    if control.has_active_restore_owner():
        raise _RowRefusal("restore_owner_active")
    pairs = control.list_retained_pairs(limit=MAX_PROJECTION_PAGE)
    if pairs.total > len(pairs.items):
        raise _RowRefusal("pair_reference_unchecked")
    if any(
        pair.pair_id == row.pair_id
        or pair.request_id == row.request_id
        or (row.protection_id is not None and pair.protection_id == row.protection_id)
        for pair in pairs.items
    ):
        raise _RowRefusal("pair_still_referenced")
    artifacts = control.list_protection_artifacts(limit=MAX_PROJECTION_PAGE)
    if artifacts.total > len(artifacts.items):
        raise _RowRefusal("artifact_reference_unchecked")
    if any(
        artifact.pair_id == row.pair_id
        or artifact.request_id == row.request_id
        or (row.protection_id is not None and artifact.protection_id == row.protection_id)
        for artifact in artifacts.items
    ):
        raise _RowRefusal("artifact_still_referenced")


def _flush_existing_parents(entries: tuple[tuple[Path, str, str], ...]) -> None:
    seen: set[Path] = set()
    for path, _expected, location in entries:
        parent = path.parent
        if parent in seen:
            continue
        seen.add(parent)
        try:
            os.lstat(parent)
        except FileNotFoundError:
            continue
        try:
            fsync_directory(parent)
        except Exception as exc:
            raise _RowRefusal(_reason_code(exc), location) from exc


def _remove_row(
    control: SystemRecoveryControl,
    config: AppConfig,
    row: PairRemoval,
    should_stop,
) -> None:
    _row_allowed(control, row)
    entries = _deletion_paths(config, build_layout(config), row)
    states: list[str] = []
    for path, expected, location in entries:
        if _stop_requested(should_stop):
            raise _Stopped()
        states.append(_inspect_path(path, expected, location))
    for (path, _expected, location), state in zip(entries, states):
        if state == "absent":
            continue
        if _stop_requested(should_stop):
            raise _Stopped()
        try:
            if state == "file":
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    continue
            else:
                try:
                    shutil.rmtree(path)
                except FileNotFoundError:
                    continue
            fsync_directory(path.parent)
        except Exception as exc:
            raise _RowRefusal(_reason_code(exc), location) from exc
    for path, _expected, location in entries:
        try:
            os.lstat(path)
        except FileNotFoundError:
            continue
        raise _RowRefusal("path_still_present", location)
    if _stop_requested(should_stop):
        raise _Stopped()
    # A killed earlier run may have unlinked paths without flushing their directories;
    # flush them before removed_at so a power loss cannot bring a file back after the row ends.
    _flush_existing_parents(entries)
    try:
        control.finish_pair_removal(row.pair_id)
    except Exception as exc:
        raise _RowRefusal(_reason_code(exc), "row/row") from exc


def _finished_row_absent(config: AppConfig, layout, row: PairRemoval) -> bool:
    entries = _deletion_paths(config, layout, row)
    for path, _expected, location in entries:
        try:
            os.lstat(path)
        except FileNotFoundError:
            continue
        except Exception as exc:
            raise _RowRefusal(_reason_code(exc), location) from exc
        return False
    return True


def finish_pair_removals(config: AppConfig, *, should_stop=None) -> bool:
    control = None
    removed = 0
    unfinished = 0
    reappeared = 0
    leftovers_failed = 0
    layout = None
    try:
        if _stop_requested(should_stop):
            logger.info("system recovery pair removal stopped: removed=0 unfinished=0 reappeared=0")
            return False
        control = SystemRecoveryControl(config)
        rows = control.begin_pair_removals()
        finished_rows = tuple(row for row in control.list_pair_removals() if row.removed_at is not None)
        if not rows and not finished_rows:
            logger.info("system recovery pair removal complete: removed=0 unfinished=0 reappeared=0")
            return True
        work = tuple((row, True) for row in rows) + tuple((row, False) for row in finished_rows)
        for index, (row, is_unfinished) in enumerate(work):
            if _stop_requested(should_stop):
                if is_unfinished:
                    unfinished = len(rows) - min(index, len(rows))
                logger.warning(
                    "system recovery pair removal stopped: removed=%d unfinished=%d reappeared=%d",
                    removed,
                    unfinished,
                    reappeared,
                )
                return False
            try:
                if not is_unfinished:
                    if layout is None:
                        layout = build_layout(config)
                    if _finished_row_absent(config, layout, row):
                        continue
                _remove_row(control, config, row, should_stop)
                if is_unfinished:
                    removed += 1
                else:
                    reappeared += 1
            except _Stopped:
                if is_unfinished:
                    unfinished = len(rows) - min(index, len(rows))
                logger.warning(
                    "system recovery pair removal stopped: removed=%d unfinished=%d reappeared=%d",
                    removed,
                    unfinished,
                    reappeared,
                )
                return False
            except Exception as exc:
                code = _reason_code(exc)
                location = _location_of(exc)
                if is_unfinished:
                    unfinished += 1
                    logger.warning(
                        "system recovery pair removal row incomplete: location=%s reason=%s removed=%d"
                        " unfinished=%d reappeared=%d",
                        location,
                        code,
                        removed,
                        unfinished,
                        reappeared,
                    )
                else:
                    leftovers_failed += 1
                    logger.warning(
                        "system recovery pair removal leftover incomplete: location=%s reason=%s"
                        " removed=%d unfinished=%d reappeared=%d",
                        location,
                        code,
                        removed,
                        unfinished,
                        reappeared,
                    )
        if unfinished or leftovers_failed:
            logger.warning(
                "system recovery pair removal incomplete: removed=%d unfinished=%d reappeared=%d",
                removed,
                unfinished,
                reappeared,
            )
            return False
        logger.info(
            "system recovery pair removal complete: removed=%d unfinished=0 reappeared=%d",
            removed,
            reappeared,
        )
        return True
    except Exception as exc:
        logger.warning(
            "system recovery pair removal failed: location=%s reason=%s removed=%d unfinished=%d reappeared=%d",
            _location_of(exc),
            _reason_code(exc),
            removed,
            unfinished,
            reappeared,
        )
        return False
    finally:
        if control is not None:
            try:
                control.close()
            except Exception:
                logger.warning(
                    "system recovery pair removal close failed: reason=close_failed removed=%d unfinished=%d"
                    " reappeared=%d",
                    removed,
                    unfinished,
                    reappeared,
                )


__all__ = ["finish_pair_removals", "leftovers_recognised"]
