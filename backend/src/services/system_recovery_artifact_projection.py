"""A2b-I2 pure supplied-metadata ownership projection over closed recovery DTOs.

This module recognizes only structural metadata ownership from caller-supplied
snapshot, bounded pages, inventory observations and successful fence getter
observations. It performs no I/O, SQLite, configuration, control or storage
access, and its labels are never readiness, selectability, cleanup or resume
authority.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any

from src.services.system_backup_types import MAX_DB_BYTES, MAX_FILES, MAX_MANIFEST_BYTES, MAX_SET_BYTES
from src.services.system_recovery_errors import invalid_input
from src.services.system_recovery_types import (
    MAX_PROJECTION_PAGE,
    MAX_STORED_PAIRS,
    PAIR_STATES,
    PARENT_SCAN_LIMIT,
    PROTECTION_ARTIFACT_STATES,
    RESOURCE_KINDS,
    ArtifactPairProjection,
    ArtifactProtectionProjection,
    FenceObservation,
    GenerationSnapshot,
    ProjectedArtifactEntry,
    ProtectionArtifact,
    ProtectionArtifactPage,
    RecoveryArtifactEntry,
    RecoveryArtifactInventory,
    RecoveryArtifactMetadataProjection,
    RecoveryArtifactScope,
    RequestFenceEvidence,
    RetainedPair,
    RetainedPairPage,
    canonical_bytes,
    derive_protection_id,
    is_hex_id,
)

PROJECTION_REASONS = (
    "alias_present",
    "anchor_mismatch",
    "companion_present",
    "counter_ahead",
    "fence_conflict",
    "fence_unobserved",
    "generation_mismatch",
    "global_blocked",
    "inode_conflict",
    "intent_unfenced",
    "inventory_incomplete",
    "inventory_inconsistent",
    "kind_unclassified",
    "member_invalid",
    "metadata_conflict",
    "metadata_inconsistent",
    "metrics_invalid",
    "page_inconsistent",
    "page_partial",
    "pair_binding",
    "pair_missing",
    "pair_shape",
    "protection_missing",
    "retained_metadata",
    "role_invalid",
    "role_missing",
    "role_unobserved",
    "row_shape",
    "scope_unobserved",
    "state_mismatch",
    "verified_incomplete",
)

_VERIFIED_RETAINED = "metadata_verified_retained"
_OWNED_INCOMPLETE = "owned_incomplete"
_UNKNOWN = "unknown"

_MAX_FENCE_COUNTER = (1 << 63) - 2
_MAX_INT_COUNTER = (1 << 63) - 1
_MAX_UINT64 = (1 << 64) - 1
_MAX_SCOPES = 3
_MAX_ROLES_PER_SCOPE = 5
_MAX_ENTRIES = 3 * PARENT_SCAN_LIMIT
_MAX_FENCES = 2 * MAX_PROJECTION_PAGE

_SAFE_STRING_RE = re.compile(r"[A-Za-z0-9_.:+-]{0,256}")
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")

_I1_ROLES = frozenset({"database", "logos", "organization_logos", "history_objects", "marker_temp"})
_RESOURCE_ROLES = tuple(sorted(RESOURCE_KINDS))
_I1_KINDS = frozenset({"stage", "old", "protection"})
_I1_FILE_TYPES = frozenset({"regular", "directory", "symlink", "other"})
_I1_SCOPE_STATUSES = frozenset({"complete", "absent", "unsafe", "error", "overflow", "aliased"})
_I1_INVENTORY_STATUSES = frozenset({"complete", "incomplete", "path_overlap", "unsupported"})


# --- tier 1 structural and bounded primitive validation --------------------


def _reject() -> None:
    raise invalid_input() from None


def _expect(value: object, expected: type) -> Any:
    if type(value) is not expected:
        _reject()
    return value


def _safe_str(value: object, max_length: int = 256) -> str:
    if type(value) is not str or len(value) > max_length or _SAFE_STRING_RE.fullmatch(value) is None:
        _reject()
    return value


def _optional_str(value: object, max_length: int = 256) -> None:
    if value is not None:
        _safe_str(value, max_length=max_length)


def _int_in(value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        _reject()
    return value


def _optional_int(value: object, low: int, high: int) -> None:
    if value is not None:
        _int_in(value, low, high)


def _bool(value: object) -> bool:
    if type(value) is not bool:
        _reject()
    return value


def _tuple(value: object) -> tuple[Any, ...]:
    return _expect(value, tuple)


def _validate_snapshot(snapshot: object) -> GenerationSnapshot:
    snap = _expect(snapshot, GenerationSnapshot)
    for value in (snap.installation_id, snap.control_id):
        _safe_str(value, max_length=32)
        if not is_hex_id(value, 32):
            _reject()
    _safe_str(snap.generation, max_length=64)
    if not is_hex_id(snap.generation, 64):
        _reject()
    _int_in(snap.counter, 0, _MAX_FENCE_COUNTER)
    return snap


def _validate_scope(scope: object) -> RecoveryArtifactScope:
    item = _expect(scope, RecoveryArtifactScope)
    roles = _tuple(item.roles)
    if len(roles) > _MAX_ROLES_PER_SCOPE:
        _reject()
    for role in roles:
        checked = _safe_str(role)
        if checked not in _I1_ROLES:
            _reject()
    status = _safe_str(item.status)
    if status not in _I1_SCOPE_STATUSES:
        _reject()
    _optional_int(item.device, 0, _MAX_UINT64)
    _optional_int(item.inode, 0, _MAX_UINT64)
    return item


def _validate_entry(entry: object) -> RecoveryArtifactEntry:
    item = _expect(entry, RecoveryArtifactEntry)
    role = _safe_str(item.role)
    if role not in _I1_ROLES:
        _reject()
    if item.kind is None:
        if role != "marker_temp":
            _reject()
    else:
        kind = _safe_str(item.kind)
        if kind not in _I1_KINDS or role == "marker_temp":
            _reject()
    _safe_str(item.token, max_length=64)
    _optional_str(item.companion)
    _bool(item.newline_alias)
    file_type = _safe_str(item.file_type)
    if file_type not in _I1_FILE_TYPES:
        _reject()
    _int_in(item.nlink, 0, _MAX_UINT64)
    _int_in(item.device, 0, _MAX_UINT64)
    _int_in(item.inode, 0, _MAX_UINT64)
    _bool(item.service_owned)
    return item


def _validate_inventory(inventory: object) -> RecoveryArtifactInventory:
    item = _expect(inventory, RecoveryArtifactInventory)
    status = _safe_str(item.status)
    if status not in _I1_INVENTORY_STATUSES:
        _reject()
    scopes = _tuple(item.scopes)
    if len(scopes) > _MAX_SCOPES:
        _reject()
    for scope in scopes:
        _validate_scope(scope)
    entries = _tuple(item.entries)
    if len(entries) > _MAX_ENTRIES:
        _reject()
    for entry in entries:
        _validate_entry(entry)
    _int_in(item.unknown_reserved_count, 0, _MAX_INT_COUNTER)
    _safe_str(item.digest, max_length=64)
    return item


def _validate_protection(row: object) -> ProtectionArtifact:
    item = _expect(row, ProtectionArtifact)
    for value in (
        item.protection_id,
        item.request_id,
        item.pair_id,
        item.installation_id,
        item.control_id,
        item.pre_generation,
        item.created_at,
    ):
        _safe_str(value, max_length=64)
    _safe_str(item.state)
    _int_in(item.pre_counter, 0, _MAX_FENCE_COUNTER - 1)
    _optional_str(item.manifest_sha256, max_length=64)
    for value in (item.database_bytes, item.file_count, item.total_bytes, item.stored_bytes):
        _optional_int(value, 0, _MAX_INT_COUNTER)
    _optional_str(item.verified_at, max_length=64)
    return item


def _validate_pair(row: object) -> RetainedPair:
    item = _expect(row, RetainedPair)
    for value in (item.pair_id, item.request_id, item.created_at):
        _safe_str(value, max_length=64)
    _safe_str(item.state)
    _optional_str(item.protection_id, max_length=64)
    _optional_str(item.old_generation_id, max_length=64)
    _optional_str(item.activated_at, max_length=64)
    return item


def _validate_evidence(evidence: object) -> RequestFenceEvidence:
    item = _expect(evidence, RequestFenceEvidence)
    for value in (
        item.request_id,
        item.installation_id,
        item.control_id,
        item.pre_generation,
        item.post_generation,
        item.committed_at,
    ):
        _safe_str(value, max_length=64)
    _int_in(item.pre_counter, 0, _MAX_FENCE_COUNTER - 1)
    _int_in(item.post_counter, 0, _MAX_INT_COUNTER)
    return item


def _validate_observation(observation: object) -> FenceObservation:
    item = _expect(observation, FenceObservation)
    _safe_str(item.request_id, max_length=64)
    if item.evidence is not None:
        _validate_evidence(item.evidence)
    return item


def _validate_page(page: object, page_type: type, row_validator: Any) -> Any:
    checked = _expect(page, page_type)
    items = _tuple(checked.items)
    if len(items) > MAX_PROJECTION_PAGE:
        _reject()
    _int_in(checked.total, 0, _MAX_INT_COUNTER)
    _int_in(checked.limit, 1, MAX_PROJECTION_PAGE)
    for item in items:
        row_validator(item)
    return checked


def _validate_fences(fences: object) -> tuple[FenceObservation, ...]:
    items = _tuple(fences)
    if len(items) > _MAX_FENCES:
        _reject()
    for observation in items:
        _validate_observation(observation)
    return items


# --- semantic helpers ------------------------------------------------------


def _valid_timestamp(value: object) -> bool:
    if type(value) is not str or not 1 <= len(value) <= 64:
        return False
    if _TIMESTAMP_RE.fullmatch(value) is None:
        return False
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except (ValueError, OverflowError):
        return False
    return parsed.tzinfo is not None


def _metrics_valid(
    manifest_sha256: object,
    database_bytes: object,
    file_count: object,
    total_bytes: object,
    stored_bytes: object,
) -> bool:
    if type(manifest_sha256) is not str or not is_hex_id(manifest_sha256, 64):
        return False
    if any(type(value) is not int for value in (database_bytes, file_count, total_bytes, stored_bytes)):
        return False
    assert isinstance(database_bytes, int) and isinstance(file_count, int)
    assert isinstance(total_bytes, int) and isinstance(stored_bytes, int)
    return (
        0 < database_bytes <= MAX_DB_BYTES
        and 0 <= file_count <= MAX_FILES
        and database_bytes <= total_bytes <= MAX_SET_BYTES
        and 0 < stored_bytes - total_bytes <= MAX_MANIFEST_BYTES
        and (file_count != 0 or total_bytes == database_bytes)
    )


def _entry_identity(entry: RecoveryArtifactEntry) -> tuple[Any, ...]:
    return (
        entry.role,
        entry.kind,
        entry.token,
        entry.companion,
        entry.newline_alias,
        entry.file_type,
        entry.nlink,
        entry.device,
        entry.inode,
        entry.service_owned,
    )


def _pair_shape_reasons(pair: RetainedPair) -> set[str]:
    reasons: set[str] = set()
    if not is_hex_id(pair.pair_id, 32) or not is_hex_id(pair.request_id, 32):
        reasons.add("pair_shape")
    if pair.state not in PAIR_STATES:
        reasons.add("pair_shape")
    if not _valid_timestamp(pair.created_at):
        reasons.add("pair_shape")
    if pair.state == "incomplete":
        if pair.protection_id is not None or pair.old_generation_id is not None or pair.activated_at is not None:
            reasons.add("pair_shape")
    elif pair.state == "active" and (
        pair.protection_id is None
        or not is_hex_id(pair.protection_id, 32)
        or pair.old_generation_id is None
        or not is_hex_id(pair.old_generation_id, 32)
        or pair.activated_at is None
        or not _valid_timestamp(pair.activated_at)
    ):
        reasons.add("pair_shape")
    return reasons


def _member_reasons(entry: RecoveryArtifactEntry, role: str, scope: RecoveryArtifactScope) -> set[str]:
    reasons: set[str] = set()
    if entry.companion is not None:
        reasons.add("companion_present")
    if entry.newline_alias:
        reasons.add("alias_present")
    if entry.service_owned is not True:
        reasons.add("member_invalid")
    expected_type = "regular" if role == "database" else "directory"
    if entry.file_type != expected_type:
        reasons.add("member_invalid")
    if role == "database":
        if entry.nlink != 1:
            reasons.add("member_invalid")
    elif entry.nlink < 1:
        reasons.add("member_invalid")
    if scope.device is None or entry.device != scope.device:
        reasons.add("member_invalid")
    return reasons


def _evidence_binds(
    evidence: RequestFenceEvidence,
    observation: FenceObservation,
    row: ProtectionArtifact,
    snapshot: GenerationSnapshot,
) -> bool:
    if evidence.request_id != observation.request_id or evidence.request_id != row.request_id:
        return False
    if not (
        is_hex_id(evidence.request_id, 32)
        and is_hex_id(evidence.installation_id, 32)
        and is_hex_id(evidence.control_id, 32)
        and is_hex_id(evidence.pre_generation, 64)
        and is_hex_id(evidence.post_generation, 64)
    ):
        return False
    if not (
        is_hex_id(row.request_id, 32)
        and is_hex_id(row.installation_id, 32)
        and is_hex_id(row.control_id, 32)
        and is_hex_id(row.pre_generation, 64)
    ):
        return False
    if not _valid_timestamp(evidence.committed_at):
        return False
    if evidence.installation_id != row.installation_id or evidence.installation_id != snapshot.installation_id:
        return False
    if evidence.control_id != row.control_id or evidence.control_id != snapshot.control_id:
        return False
    if evidence.pre_counter != row.pre_counter or evidence.pre_generation != row.pre_generation:
        return False
    if evidence.post_counter != evidence.pre_counter + 1:
        return False
    if evidence.post_generation == evidence.pre_generation:
        return False
    if evidence.post_counter > snapshot.counter:
        return False
    return not (evidence.post_counter == snapshot.counter and evidence.post_generation != snapshot.generation)


# --- global coverage and conflict diagnostics ------------------------------


def _inventory_globals(inventory: RecoveryArtifactInventory, global_reasons: set[str]) -> dict[str, list[int]]:
    if inventory.status != "complete":
        global_reasons.add("inventory_incomplete")
    if not is_hex_id(inventory.digest, 64):
        global_reasons.add("inventory_inconsistent")
    role_scopes: dict[str, list[int]] = {role: [] for role in _I1_ROLES}
    identity_counts: dict[tuple[int, int], int] = {}
    for index, scope in enumerate(inventory.scopes):
        if len(scope.roles) == 0 or len(set(scope.roles)) != len(scope.roles):
            global_reasons.add("inventory_inconsistent")
        if "marker_temp" in scope.roles and "database" not in scope.roles:
            global_reasons.add("inventory_inconsistent")
        if scope.status == "complete" and (scope.device is None or scope.inode is None):
            global_reasons.add("inventory_inconsistent")
        if scope.device is not None and scope.inode is not None:
            key = (scope.device, scope.inode)
            identity_counts[key] = identity_counts.get(key, 0) + 1
        for role in scope.roles:
            role_scopes[role].append(index)
    if any(count > 1 for count in identity_counts.values()):
        global_reasons.add("inventory_inconsistent")
    for role in _I1_ROLES:
        if len(role_scopes[role]) > 1:
            global_reasons.add("inventory_inconsistent")
    for role in _RESOURCE_ROLES:
        occurrences = role_scopes[role]
        if not occurrences:
            global_reasons.add("scope_unobserved")
        elif len(occurrences) == 1:
            status = inventory.scopes[occurrences[0]].status
            if status not in {"complete", "absent"}:
                global_reasons.add("scope_unobserved")
    return role_scopes


def _entry_globals(
    inventory: RecoveryArtifactInventory,
    role_scopes: dict[str, list[int]],
    global_reasons: set[str],
) -> dict[int, set[str]]:
    own: dict[int, set[str]] = {index: set() for index in range(len(inventory.entries))}
    structural: dict[tuple[Any, ...], int] = {}
    inode_counts: dict[tuple[int, int], int] = {}
    for entry in inventory.entries:
        key = _entry_identity(entry)
        structural[key] = structural.get(key, 0) + 1
        inode_key = (entry.device, entry.inode)
        inode_counts[inode_key] = inode_counts.get(inode_key, 0) + 1
    if any(count > 1 for count in structural.values()):
        global_reasons.add("metadata_conflict")
    if any(count > 1 for count in inode_counts.values()):
        global_reasons.add("inode_conflict")
    for index, entry in enumerate(inventory.entries):
        reasons = own[index]
        if structural[_entry_identity(entry)] > 1:
            reasons.add("metadata_conflict")
        if inode_counts[(entry.device, entry.inode)] > 1:
            reasons.add("inode_conflict")
        if entry.companion is not None:
            reasons.add("companion_present")
        if entry.newline_alias:
            reasons.add("alias_present")
        occurrences = role_scopes.get(entry.role, [])
        if not occurrences or any(inventory.scopes[i].status != "complete" for i in occurrences):
            global_reasons.add("metadata_conflict")
            reasons.add("metadata_conflict")
    return own


def _metadata_globals(
    protections: ProtectionArtifactPage,
    pairs: RetainedPairPage,
    global_reasons: set[str],
) -> None:
    for values, reason in (
        ([row.protection_id for row in protections.items], "metadata_conflict"),
        ([row.request_id for row in protections.items], "metadata_conflict"),
        ([row.pair_id for row in protections.items], "metadata_conflict"),
        ([row.pair_id for row in pairs.items], "metadata_conflict"),
        ([row.request_id for row in pairs.items], "metadata_conflict"),
    ):
        if len(set(values)) != len(values):
            global_reasons.add(reason)
    active_claims: dict[str, int] = {}
    for pair in pairs.items:
        if pair.state == "active" and pair.protection_id is not None:
            active_claims[pair.protection_id] = active_claims.get(pair.protection_id, 0) + 1
    if any(count > 1 for count in active_claims.values()):
        global_reasons.add("metadata_conflict")
    if len(protections.items) > MAX_STORED_PAIRS or protections.total > MAX_STORED_PAIRS:
        global_reasons.add("metadata_inconsistent")
    if len(pairs.items) > MAX_STORED_PAIRS or pairs.total > MAX_STORED_PAIRS:
        global_reasons.add("metadata_inconsistent")
    for page in (protections, pairs):
        count = len(page.items)
        if page.total > count:
            global_reasons.add("page_partial")
        if page.total < count or count > page.limit:
            global_reasons.add("page_inconsistent")


def _fence_globals(
    observations: tuple[FenceObservation, ...],
    observations_by_request: dict[str, list[FenceObservation]],
    protections: ProtectionArtifactPage,
    pairs: RetainedPairPage,
    global_reasons: set[str],
) -> None:
    for observation in observations:
        if not is_hex_id(observation.request_id, 32):
            global_reasons.add("fence_conflict")
        if len(observations_by_request[observation.request_id]) > 1:
            global_reasons.add("fence_conflict")
        if observation.evidence is not None and observation.evidence.request_id != observation.request_id:
            global_reasons.add("fence_conflict")
    referenced = {row.request_id for row in protections.items} | {row.request_id for row in pairs.items}
    for request_id in referenced:
        matches = observations_by_request.get(request_id, [])
        if not matches:
            global_reasons.add("fence_unobserved")
        elif len(matches) > 1:
            global_reasons.add("fence_conflict")
    for pair in pairs.items:
        if pair.state == "active" and any(
            obs.evidence is None for obs in observations_by_request.get(pair.request_id, [])
        ):
            global_reasons.add("fence_conflict")


# --- per-row diagnostics ---------------------------------------------------


def _analyze_protection(
    row: ProtectionArtifact,
    snapshot: GenerationSnapshot,
    inventory: RecoveryArtifactInventory,
    role_scopes: dict[str, list[int]],
    pairs_by_id: dict[str, list[int]],
    pair_items: tuple[RetainedPair, ...],
    pair_shapes: list[set[str]],
    observations_by_request: dict[str, list[FenceObservation]],
    entry_own: dict[int, set[str]],
) -> dict[str, Any]:
    reasons: set[str] = set()
    ids_ok = (
        is_hex_id(row.protection_id, 32)
        and is_hex_id(row.request_id, 32)
        and is_hex_id(row.pair_id, 32)
        and is_hex_id(row.installation_id, 32)
        and is_hex_id(row.control_id, 32)
        and is_hex_id(row.pre_generation, 64)
    )
    if not ids_ok or not _valid_timestamp(row.created_at):
        reasons.add("row_shape")
    if row.state not in PROTECTION_ARTIFACT_STATES:
        reasons.add("row_shape")
    if row.installation_id != snapshot.installation_id or row.control_id != snapshot.control_id:
        reasons.add("anchor_mismatch")
    if row.pre_counter > snapshot.counter:
        reasons.add("counter_ahead")
    elif row.pre_counter == snapshot.counter and row.pre_generation != snapshot.generation:
        reasons.add("generation_mismatch")
    if ids_ok:
        derived = derive_protection_id(
            request_id=row.request_id,
            installation_id=row.installation_id,
            control_id=row.control_id,
            generation=row.pre_generation,
            counter=row.pre_counter,
        )
        if row.protection_id != derived:
            reasons.add("anchor_mismatch")
    reasons.update(_protection_state_reasons(row))
    bound_pair_ok, bound_pair_state = _protection_pair_binding(row, reasons, pairs_by_id, pair_items, pair_shapes)
    fence_ok_none, fence_ok_present = _protection_fence_binding(
        row, snapshot, reasons, observations_by_request, pair_items
    )
    role_states = _protection_role_states(row, reasons, inventory, role_scopes, entry_own)
    classification, local_reasons = _choose_protection_classification(
        row,
        reasons,
        role_states,
        bound_pair_ok,
        bound_pair_state,
        fence_ok_none,
        fence_ok_present,
    )
    return {"reasons": local_reasons, "role_states": role_states, "classification": classification}


def _protection_state_reasons(row: ProtectionArtifact) -> set[str]:
    reasons: set[str] = set()
    if row.state == "intent":
        if any(
            value is not None
            for value in (
                row.manifest_sha256,
                row.database_bytes,
                row.file_count,
                row.total_bytes,
                row.stored_bytes,
                row.verified_at,
            )
        ):
            reasons.add("state_mismatch")
    elif row.state == "verified":
        if row.verified_at is None or not _valid_timestamp(row.verified_at):
            reasons.add("row_shape")
        if not _metrics_valid(
            row.manifest_sha256,
            row.database_bytes,
            row.file_count,
            row.total_bytes,
            row.stored_bytes,
        ):
            reasons.add("metrics_invalid")
    return reasons


def _protection_pair_binding(
    row: ProtectionArtifact,
    reasons: set[str],
    pairs_by_id: dict[str, list[int]],
    pair_items: tuple[RetainedPair, ...],
    pair_shapes: list[set[str]],
) -> tuple[bool, str | None]:
    pair_indices = pairs_by_id.get(row.pair_id, [])
    if not pair_indices:
        reasons.add("pair_missing")
        return False, None
    if len(pair_indices) > 1:
        reasons.add("pair_binding")
        return False, None
    pair_index = pair_indices[0]
    pair = pair_items[pair_index]
    if pair.request_id != row.request_id or pair_shapes[pair_index]:
        reasons.add("pair_binding")
        return False, None
    if pair.state == "incomplete":
        return True, "incomplete"
    if pair.state == "active":
        if row.state != "verified":
            reasons.add("state_mismatch")
            return False, "active"
        if pair.protection_id != row.protection_id or pair.old_generation_id != row.pre_generation[:32]:
            reasons.add("pair_binding")
            return False, "active"
        return True, "active"
    reasons.add("pair_binding")
    return False, None


def _protection_fence_binding(
    row: ProtectionArtifact,
    snapshot: GenerationSnapshot,
    reasons: set[str],
    observations_by_request: dict[str, list[FenceObservation]],
    pair_items: tuple[RetainedPair, ...],
) -> tuple[bool, bool]:
    observations = observations_by_request.get(row.request_id, [])
    if not observations:
        reasons.add("fence_unobserved")
        return False, False
    if len(observations) > 1:
        reasons.add("fence_conflict")
        return False, False
    observation = observations[0]
    evidence = observation.evidence
    if evidence is None:
        active_pair = any(pair.state == "active" and pair.request_id == row.request_id for pair in pair_items)
        if active_pair:
            reasons.add("fence_conflict")
            return False, False
        return True, False
    if row.state == "intent":
        reasons.add("state_mismatch")
    if _evidence_binds(evidence, observation, row, snapshot):
        return False, True
    reasons.add("fence_conflict")
    return False, False


def _protection_role_states(
    row: ProtectionArtifact,
    reasons: set[str],
    inventory: RecoveryArtifactInventory,
    role_scopes: dict[str, list[int]],
    entry_own: dict[int, set[str]],
) -> dict[str, str]:
    candidates = [
        index
        for index, entry in enumerate(inventory.entries)
        if entry.kind == "protection" and entry.token == row.protection_id
    ]
    role_states: dict[str, str] = {}
    for role in _RESOURCE_ROLES:
        occurrences = role_scopes.get(role, [])
        role_candidates = [index for index in candidates if inventory.entries[index].role == role]
        if len(occurrences) != 1:
            role_states[role] = "unobserved"
            reasons.add("role_unobserved")
            for index in role_candidates:
                reasons.update(entry_own[index] & {"metadata_conflict", "inode_conflict"})
            continue
        scope = inventory.scopes[occurrences[0]]
        if scope.status not in {"complete", "absent"}:
            role_states[role] = "unobserved"
            reasons.add("role_unobserved")
            for index in role_candidates:
                reasons.update(entry_own[index] & {"metadata_conflict", "inode_conflict"})
            continue
        if scope.status == "absent":
            role_states[role] = "missing"
            reasons.add("role_missing")
            if role_candidates:
                reasons.add("metadata_conflict")
                for index in role_candidates:
                    entry_own[index].add("metadata_conflict")
                    reasons.add("metadata_conflict")
            continue
        if not role_candidates:
            role_states[role] = "missing"
            reasons.add("role_missing")
            continue
        valid_count = 0
        for index in role_candidates:
            own = entry_own[index]
            own.update(_member_reasons(inventory.entries[index], role, scope))
            if not own:
                valid_count += 1
        if len(role_candidates) > 1:
            for index in role_candidates:
                entry_own[index].add("member_invalid")
        if len(role_candidates) == 1 and valid_count == 1:
            role_states[role] = "present"
        else:
            role_states[role] = "invalid"
            reasons.add("role_invalid")
            for index in role_candidates:
                reasons.update(entry_own[index])
    return role_states


def _choose_protection_classification(
    row: ProtectionArtifact,
    reasons: set[str],
    role_states: dict[str, str],
    bound_pair_ok: bool,
    bound_pair_state: str | None,
    fence_ok_none: bool,
    fence_ok_present: bool,
) -> tuple[str, set[str]]:
    hard = set(reasons) - {"role_missing", "role_unobserved", "role_invalid"}
    all_present = all(role_states[role] == "present" for role in _RESOURCE_ROLES)
    no_unobserved = all(role_states[role] != "unobserved" for role in _RESOURCE_ROLES)
    no_invalid = all(role_states[role] != "invalid" for role in _RESOURCE_ROLES)
    classification = _UNKNOWN
    local_reasons = set(reasons)
    if not hard:
        if (
            row.state == "verified"
            and bound_pair_ok
            and bound_pair_state == "active"
            and fence_ok_present
            and all_present
        ):
            classification = _VERIFIED_RETAINED
            local_reasons = {"retained_metadata"}
        elif (
            row.state == "intent"
            and bound_pair_ok
            and bound_pair_state == "incomplete"
            and fence_ok_none
            and no_unobserved
            and no_invalid
        ):
            classification = _OWNED_INCOMPLETE
            local_reasons = {"intent_unfenced"}
        elif (
            row.state == "verified"
            and bound_pair_ok
            and bound_pair_state == "incomplete"
            and (fence_ok_none or fence_ok_present)
            and all_present
        ):
            classification = _OWNED_INCOMPLETE
            local_reasons = {"verified_incomplete"}
    if classification == _UNKNOWN and not local_reasons:
        local_reasons = {"state_mismatch"}
    return classification, local_reasons


def _protection_reason_union(
    indices: list[int],
    final_protection_reasons: list[tuple[str, ...]],
) -> set[str]:
    reasons: set[str] = set()
    for index in indices:
        reasons.update(final_protection_reasons[index])
    return reasons


def _classify_entry(
    entry: RecoveryArtifactEntry,
    index: int,
    entry_own: dict[int, set[str]],
    protections_by_id: dict[str, list[int]],
    analyses: list[dict[str, Any]],
    final_protection_class: list[str],
    final_protection_reasons: list[tuple[str, ...]],
) -> tuple[str | None, str, set[str]]:
    reasons = set(entry_own[index])
    if entry.kind != "protection":
        reasons.add("kind_unclassified")
        return None, _UNKNOWN, reasons
    indices = protections_by_id.get(entry.token, [])
    if not indices:
        reasons.add("protection_missing")
        return None, _UNKNOWN, reasons
    if len(indices) > 1:
        reasons.add("metadata_conflict")
        reasons.update(_protection_reason_union(indices, final_protection_reasons))
        return entry.token, _UNKNOWN, reasons
    protection_index = indices[0]
    role_state = analyses[protection_index]["role_states"].get(entry.role)
    own = set(reasons)
    if final_protection_class[protection_index] != _UNKNOWN and not own and role_state == "present":
        return entry.token, final_protection_class[protection_index], set(final_protection_reasons[protection_index])
    combined = own | set(final_protection_reasons[protection_index])
    if not combined:
        combined.add("member_invalid")
    return entry.token, _UNKNOWN, combined


def _classify_pair(
    pair: RetainedPair,
    pair_index: int,
    pair_shapes: list[set[str]],
    protection_page: ProtectionArtifactPage,
    final_protection_class: list[str],
    final_protection_reasons: list[tuple[str, ...]],
) -> tuple[str, set[str]]:
    reasons = set(pair_shapes[pair_index])
    matches = [
        index
        for index, row in enumerate(protection_page.items)
        if row.pair_id == pair.pair_id and row.request_id == pair.request_id
    ]
    if not matches:
        reasons.add("protection_missing")
        if any(row.pair_id == pair.pair_id for row in protection_page.items):
            reasons.add("pair_binding")
        return _UNKNOWN, reasons
    if len(matches) > 1:
        reasons.add("pair_binding")
        reasons.update(_protection_reason_union(matches, final_protection_reasons))
        return _UNKNOWN, reasons
    protection_index = matches[0]
    if final_protection_class[protection_index] != _UNKNOWN and not reasons:
        return final_protection_class[protection_index], set(final_protection_reasons[protection_index])
    reasons |= set(final_protection_reasons[protection_index])
    if not reasons:
        reasons.add("pair_binding")
    return _UNKNOWN, reasons


# --- canonical primitive records for deterministic hashing -----------------


def _entry_primitive(entry: RecoveryArtifactEntry) -> dict[str, Any]:
    return {
        "role": entry.role,
        "kind": entry.kind,
        "token": entry.token,
        "companion": entry.companion,
        "newline_alias": entry.newline_alias,
        "file_type": entry.file_type,
        "nlink": entry.nlink,
        "device": entry.device,
        "inode": entry.inode,
        "service_owned": entry.service_owned,
    }


def _scope_primitive(scope: RecoveryArtifactScope) -> dict[str, Any]:
    return {
        "roles": sorted(scope.roles),
        "status": scope.status,
        "device": scope.device,
        "inode": scope.inode,
    }


def _snapshot_primitive(snapshot: GenerationSnapshot) -> dict[str, Any]:
    return {
        "installation_id": snapshot.installation_id,
        "control_id": snapshot.control_id,
        "counter": snapshot.counter,
        "generation": snapshot.generation,
    }


def _inventory_primitive(inventory: RecoveryArtifactInventory) -> dict[str, Any]:
    scopes = sorted((_scope_primitive(scope) for scope in inventory.scopes), key=canonical_bytes)
    entries = sorted((_entry_primitive(entry) for entry in inventory.entries), key=canonical_bytes)
    return {
        "status": inventory.status,
        "scopes": scopes,
        "entries": entries,
        "unknown_reserved_count": inventory.unknown_reserved_count,
        "digest": inventory.digest,
    }


def _normalize_inventory(inventory: RecoveryArtifactInventory) -> RecoveryArtifactInventory:
    normalized_scopes = [
        RecoveryArtifactScope(
            roles=tuple(sorted(scope.roles)),
            status=scope.status,
            device=scope.device,
            inode=scope.inode,
        )
        for scope in inventory.scopes
    ]
    scopes = sorted(normalized_scopes, key=lambda scope: canonical_bytes(_scope_primitive(scope)))
    entries = sorted(inventory.entries, key=lambda entry: canonical_bytes(_entry_primitive(entry)))
    return RecoveryArtifactInventory(
        status=inventory.status,
        scopes=tuple(scopes),
        entries=tuple(entries),
        unknown_reserved_count=inventory.unknown_reserved_count,
        digest=inventory.digest,
    )


def _protection_primitive(row: ProtectionArtifact) -> dict[str, Any]:
    return {
        "protection_id": row.protection_id,
        "request_id": row.request_id,
        "pair_id": row.pair_id,
        "state": row.state,
        "installation_id": row.installation_id,
        "control_id": row.control_id,
        "pre_counter": row.pre_counter,
        "pre_generation": row.pre_generation,
        "manifest_sha256": row.manifest_sha256,
        "database_bytes": row.database_bytes,
        "file_count": row.file_count,
        "total_bytes": row.total_bytes,
        "stored_bytes": row.stored_bytes,
        "created_at": row.created_at,
        "verified_at": row.verified_at,
    }


def _pair_primitive(row: RetainedPair) -> dict[str, Any]:
    return {
        "pair_id": row.pair_id,
        "request_id": row.request_id,
        "state": row.state,
        "protection_id": row.protection_id,
        "old_generation_id": row.old_generation_id,
        "created_at": row.created_at,
        "activated_at": row.activated_at,
    }


def _evidence_primitive(evidence: RequestFenceEvidence) -> dict[str, Any]:
    return {
        "request_id": evidence.request_id,
        "installation_id": evidence.installation_id,
        "control_id": evidence.control_id,
        "pre_counter": evidence.pre_counter,
        "pre_generation": evidence.pre_generation,
        "post_counter": evidence.post_counter,
        "post_generation": evidence.post_generation,
        "committed_at": evidence.committed_at,
    }


def _observation_primitive(observation: FenceObservation) -> dict[str, Any]:
    return {
        "request_id": observation.request_id,
        "evidence": None if observation.evidence is None else _evidence_primitive(observation.evidence),
    }


def _page_primitive(page: Any, row_primitive: Any) -> dict[str, Any]:
    rows = sorted((row_primitive(row) for row in page.items), key=canonical_bytes)
    return {"total": page.total, "limit": page.limit, "items": rows}


def _projected_entry_primitive(output: ProjectedArtifactEntry) -> dict[str, Any]:
    return {
        "entry": _entry_primitive(output.entry),
        "protection_id": output.protection_id,
        "classification": output.classification,
        "reasons": list(output.reasons),
    }


def _projection_protection_primitive(output: ArtifactProtectionProjection) -> dict[str, Any]:
    return {
        "protection_id": output.protection_id,
        "request_id": output.request_id,
        "pair_id": output.pair_id,
        "metadata_state": output.metadata_state,
        "classification": output.classification,
        "reasons": list(output.reasons),
        "present_roles": list(output.present_roles),
        "missing_roles": list(output.missing_roles),
        "unobserved_roles": list(output.unobserved_roles),
        "invalid_roles": list(output.invalid_roles),
    }


def _projection_pair_primitive(output: ArtifactPairProjection) -> dict[str, Any]:
    return {
        "pair_id": output.pair_id,
        "request_id": output.request_id,
        "state": output.state,
        "protection_id": output.protection_id,
        "classification": output.classification,
        "reasons": list(output.reasons),
    }


# --- public pure projection ------------------------------------------------


def project_recovery_artifact_metadata(
    *,
    snapshot: GenerationSnapshot,
    inventory: RecoveryArtifactInventory,
    protections: ProtectionArtifactPage,
    pairs: RetainedPairPage,
    fences: tuple[FenceObservation, ...],
) -> RecoveryArtifactMetadataProjection:
    """Project supplied metadata into verified-retained, owned-incomplete or unknown labels."""

    snap = _validate_snapshot(snapshot)
    inv = _validate_inventory(inventory)
    inv = _normalize_inventory(inv)
    protection_page = _validate_page(protections, ProtectionArtifactPage, _validate_protection)
    pair_page = _validate_page(pairs, RetainedPairPage, _validate_pair)
    observations = _validate_fences(fences)

    global_reasons: set[str] = set()
    role_scopes = _inventory_globals(inv, global_reasons)
    entry_own = _entry_globals(inv, role_scopes, global_reasons)
    _metadata_globals(protection_page, pair_page, global_reasons)
    observations_by_request: dict[str, list[FenceObservation]] = {}
    for observation in observations:
        observations_by_request.setdefault(observation.request_id, []).append(observation)
    _fence_globals(observations, observations_by_request, protection_page, pair_page, global_reasons)

    pair_shapes = [_pair_shape_reasons(pair) for pair in pair_page.items]
    pairs_by_id: dict[str, list[int]] = {}
    for index, pair in enumerate(pair_page.items):
        pairs_by_id.setdefault(pair.pair_id, []).append(index)

    analyses = [
        _analyze_protection(
            row,
            snap,
            inv,
            role_scopes,
            pairs_by_id,
            pair_page.items,
            pair_shapes,
            observations_by_request,
            entry_own,
        )
        for row in protection_page.items
    ]
    coverage = "complete" if not global_reasons else "partial"
    coverage_reasons = tuple(sorted(global_reasons))

    protections_by_id: dict[str, list[int]] = {}
    for index, row in enumerate(protection_page.items):
        protections_by_id.setdefault(row.protection_id, []).append(index)

    protection_outputs: list[ArtifactProtectionProjection] = []
    final_protection_class: list[str] = []
    final_protection_reasons: list[tuple[str, ...]] = []
    for row, analysis in zip(protection_page.items, analyses):
        reasons = set(analysis["reasons"])
        classification = analysis["classification"]
        if global_reasons:
            classification = _UNKNOWN
            reasons |= global_reasons
            reasons.add("global_blocked")
        ordered = tuple(sorted(reasons))
        role_states = analysis["role_states"]
        protection_outputs.append(
            ArtifactProtectionProjection(
                protection_id=row.protection_id,
                request_id=row.request_id,
                pair_id=row.pair_id,
                metadata_state=row.state,
                classification=classification,
                reasons=ordered,
                present_roles=tuple(sorted(role for role in _RESOURCE_ROLES if role_states[role] == "present")),
                missing_roles=tuple(sorted(role for role in _RESOURCE_ROLES if role_states[role] == "missing")),
                unobserved_roles=tuple(sorted(role for role in _RESOURCE_ROLES if role_states[role] == "unobserved")),
                invalid_roles=tuple(sorted(role for role in _RESOURCE_ROLES if role_states[role] == "invalid")),
            )
        )
        final_protection_class.append(classification)
        final_protection_reasons.append(ordered)

    entry_outputs: list[ProjectedArtifactEntry] = []
    for index, entry in enumerate(inv.entries):
        protection_id, classification, reasons = _classify_entry(
            entry,
            index,
            entry_own,
            protections_by_id,
            analyses,
            final_protection_class,
            final_protection_reasons,
        )
        if global_reasons:
            classification = _UNKNOWN
            reasons |= global_reasons
            reasons.add("global_blocked")
        if classification == _UNKNOWN and not reasons:
            reasons.add("member_invalid")
        entry_outputs.append(
            ProjectedArtifactEntry(
                entry=entry,
                protection_id=protection_id,
                classification=classification,
                reasons=tuple(sorted(reasons)),
            )
        )

    pair_outputs: list[ArtifactPairProjection] = []
    for index, pair in enumerate(pair_page.items):
        classification, reasons = _classify_pair(
            pair,
            index,
            pair_shapes,
            protection_page,
            final_protection_class,
            final_protection_reasons,
        )
        if global_reasons:
            classification = _UNKNOWN
            reasons |= global_reasons
            reasons.add("global_blocked")
        if classification == _UNKNOWN and not reasons:
            reasons.add("pair_binding")
        pair_outputs.append(
            ArtifactPairProjection(
                pair_id=pair.pair_id,
                request_id=pair.request_id,
                state=pair.state,
                protection_id=pair.protection_id,
                classification=classification,
                reasons=tuple(sorted(reasons)),
            )
        )

    protection_outputs.sort(key=lambda output: canonical_bytes(_projection_protection_primitive(output)))
    entry_outputs.sort(key=lambda output: canonical_bytes(_projected_entry_primitive(output)))
    pair_outputs.sort(key=lambda output: canonical_bytes(_projection_pair_primitive(output)))

    payload = {
        "version": 1,
        "snapshot": _snapshot_primitive(snap),
        "inventory": _inventory_primitive(inv),
        "protections_page": _page_primitive(protection_page, _protection_primitive),
        "pairs_page": _page_primitive(pair_page, _pair_primitive),
        "fence_observations": sorted(
            (_observation_primitive(observation) for observation in observations), key=canonical_bytes
        ),
        "result": {
            "protection_total": protection_page.total,
            "pair_total": pair_page.total,
            "coverage": coverage,
            "coverage_reasons": list(coverage_reasons),
            "entries": [_projected_entry_primitive(output) for output in entry_outputs],
            "protections": [_projection_protection_primitive(output) for output in protection_outputs],
            "pairs": [_projection_pair_primitive(output) for output in pair_outputs],
        },
    }
    digest = hashlib.sha256(canonical_bytes(payload)).hexdigest()
    return RecoveryArtifactMetadataProjection(
        snapshot=snap,
        inventory=inv,
        protection_total=protection_page.total,
        pair_total=pair_page.total,
        coverage=coverage,
        coverage_reasons=coverage_reasons,
        entries=tuple(entry_outputs),
        protections=tuple(protection_outputs),
        pairs=tuple(pair_outputs),
        digest=digest,
    )
