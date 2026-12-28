"""C8 whole-system recovery closed types, bounds and canonical digests.

Only fixed identifiers and typed metadata cross the control boundary; physical
paths, bearer tokens, password material and captured payloads never do.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

# --- bounds ---------------------------------------------------------------
REVIEW_TTL_SECONDS = 600
MAX_GLOBAL_REVIEWS = 32
MAX_ACTIVE_REVIEWS_PER_ACTOR = 1
EXPIRED_REVIEW_SWEEP = 100
MAX_RETENTION_PAIRS = 4
# Four retained pairs plus the pair a running restore has registered but not replaced yet.
MAX_STORED_PAIRS = MAX_RETENTION_PAIRS + 1
# Raise this when the announced safety changes of a restore change; it ends open reviews.
# When raising it, the guard in _move_to_removal_in must also accept the previous version,
# otherwise a restore interrupted before the update can never release its announced pair.
CONTRACT_VERSION = "c8-recovery-contract-v2"
MAX_SWITCH_INTENTS_PER_REQUEST = 64
MAX_ROLLBACK_ATTEMPTS = 2
ROLLBACK_ATTEMPT_SECONDS = 600
PROOF_WINDOW_SECONDS = 900
PROOF_MAX_ACTOR_FAILURES = 5
PROOF_MAX_INSTALLATION_FAILURES = 20
PROOF_MAX_PASSWORD_BYTES = 1024
PARENT_SCAN_LIMIT = 10000
MAX_PLAN_BYTES = 16 * 1024 * 1024
MAX_PROJECTION_PAGE = 100
MAX_REVIEW_PROJECTION_BYTES = 256 * 1024
MAX_RECEIPT_BYTES = 16 * 1024
MAX_MARKER_BYTES = 4096
MAX_HEX_ID = 32
MAX_HEX_DIGEST = 64

# --- inspection states ----------------------------------------------------
FRESH = "fresh"
INITIALIZED = "initialized"
BLOCKED_PARTIAL_INIT = "blocked_partial_init"
BLOCKED_LOST_ANCHOR = "blocked_lost_anchor"
BLOCKED_INVALID_MARKER = "blocked_invalid_marker"
BLOCKED_INVALID_CONTROL = "blocked_invalid_control"
BLOCKED_COUNTER_MISMATCH = "blocked_counter_mismatch"
BLOCKED_ARTIFACTS = "blocked_artifacts"
BLOCKED_ACTIVE_MISSING = "blocked_active_missing"
BLOCKED_PATH = "blocked_path"
BLOCKED_SCAN = "blocked_scan"
BLOCKED_UNKNOWN_ARTIFACT = "blocked_unknown_artifact"
BLOCKED_UNSUPPORTED = "blocked_unsupported"

PENDING_PREPARE_UNFENCED = "prepare_unfenced"
PENDING_MARKER_ADVANCED = "marker_advanced"

# --- coarse maintenance status ------------------------------------------
MAINTENANCE_NORMAL = "normal"
MAINTENANCE_RECOVERY_IN_PROGRESS = "recovery_in_progress"
MAINTENANCE_RECOVERY_BLOCKED = "recovery_blocked"

# --- request phases -------------------------------------------------------
REQUEST_PHASES = (
    "accepted",
    "admission_closed",
    "quiescent",
    "protection_verified",
    "staged_verified",
    "auth_fenced",
    "switching",
    "verifying",
    "completed",
    "aborted_before_switch",
    "rolling_back",
    "rolled_back",
    "blocked",
)
TERMINAL_PHASES = frozenset({"completed", "aborted_before_switch", "rolled_back", "blocked"})
OWNER_RELEASE_PHASES = frozenset({"completed", "aborted_before_switch", "rolled_back"})
PRE_FENCE_PHASES = frozenset({"accepted", "admission_closed", "quiescent", "protection_verified", "staged_verified"})
ROLLBACK_ALLOWED_PHASES = frozenset({"auth_fenced", "switching", "verifying", "rolling_back"})
SWITCH_INTENT_PHASES = frozenset({"auth_fenced", "switching", "verifying", "rolling_back"})
# Only informational, caller-appendable events; phase/fence/terminal/rollback
# facts are appended exclusively by the dedicated transactional methods.
CALLER_JOURNAL_EVENTS = frozenset({"protection_started"})

# --- closed vocabularies --------------------------------------------------
TARGET_KINDS = frozenset({"full_set", "protection"})
PLAN_KINDS = ("target", "rollback")
RESOURCE_KINDS = frozenset({"database", "logos", "organization_logos", "history_objects"})
SWITCH_ACTIONS = frozenset({"park_old", "activate_staged", "restore_old", "restore_staged"})
SWITCH_RESULTS = frozenset({"intent", "verified", "mismatch", "failed"})
ROLLBACK_ATTEMPT_STATUSES = frozenset({"in_progress", "failed", "verified"})
ROLLBACK_DETAIL_CODES = frozenset({"rollback_failed", "verification_failed", "interrupted"})
PAIR_STATES = frozenset({"incomplete", "active"})
PROTECTION_ARTIFACT_STATES = frozenset({"intent", "verified"})
JOURNAL_EVENTS = frozenset(
    {
        "accepted",
        "admission_closed",
        "quiescent",
        "protection_verified",
        "staged_verified",
        "auth_fenced",
        "switching",
        "verifying",
        "completed",
        "aborted_before_switch",
        "rolling_back",
        "rolled_back",
        "blocked",
        "plan_recorded",
        "fence_prepared",
        "fence_committed",
        "protection_started",
        "switch_intent_recorded",
        "switch_intent_completed",
        "rollback_attempt_started",
        "rollback_attempt_failed",
        "rollback_attempt_verified",
    }
)


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def is_hex_id(value: object, length: int = MAX_HEX_ID) -> bool:
    return isinstance(value, str) and len(value) == length and all(ch in "0123456789abcdef" for ch in value)


@dataclass(frozen=True)
class InstallationMarker:
    installation_id: str
    control_id: str
    fence_counter: int


@dataclass(frozen=True)
class GenerationSnapshot:
    installation_id: str
    control_id: str
    counter: int
    generation: str


@dataclass(frozen=True)
class RecoveryActor:
    user_id: int
    username: str
    auth_version: int
    generation: str


@dataclass(frozen=True)
class TargetAdminProof:
    """Safe proof metadata only; no password, hash or bearer material is stored."""

    target_user_id: int
    target_username: str
    verified_at: str


@dataclass(frozen=True)
class RequestFenceEvidence:
    """Immutable request-bound fence evidence recorded by the authoritative completion."""

    request_id: str
    installation_id: str
    control_id: str
    pre_counter: int
    pre_generation: str
    post_counter: int
    post_generation: str
    committed_at: str


@dataclass(frozen=True)
class RecoveryReview:
    review_id: str
    actor_user_id: int
    actor_username: str
    actor_auth_version: int
    generation: str
    target_kind: str
    target_id: str
    expected_manifest_sha256: str
    compatibility_digest: str
    contract_digest: str
    proof: TargetAdminProof
    pin_id: int
    created_at: str
    expires_at: str


@dataclass(frozen=True)
class ReviewPublication:
    review: RecoveryReview
    token: str = field(repr=False)


@dataclass(frozen=True)
class ProofReservation:
    """One persisted conservative proof-attempt slot; no credential material."""

    reservation_id: int
    actor_user_id: int
    reserved_at: str
    expires_at: str


@dataclass(frozen=True)
class RecoveryRequestView:
    request_id: str
    actor_user_id: int
    actor_username: str
    actor_auth_version: int
    generation: str
    target_kind: str
    target_id: str
    expected_manifest_sha256: str
    compatibility_digest: str
    contract_digest: str
    phase: str
    outcome: str | None
    rollback_attempts_used: int
    rollback_attempts_remaining: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class RecoveryRequestRecord:
    view: RecoveryRequestView
    review_id: str
    input_hash: str
    source_pin_id: int


@dataclass(frozen=True)
class AcceptanceResult:
    request: RecoveryRequestView
    replayed: bool


@dataclass(frozen=True)
class ActivationPlanDescriptor:
    plan_kind: str
    plan_id: str
    plan_sha256: str
    byte_length: int
    binding_digest: str


@dataclass(frozen=True)
class ActivationPlanRecord:
    request_id: str
    plan_kind: str
    plan_id: str
    plan_sha256: str
    byte_length: int
    binding_digest: str
    descriptor_sha256: str
    created_at: str


@dataclass(frozen=True)
class RecoveryJournalEntry:
    request_id: str
    seq: int
    event_code: str
    occurred_at: str


@dataclass(frozen=True)
class JournalPage:
    items: tuple[RecoveryJournalEntry, ...]
    total: int
    limit: int


@dataclass(frozen=True)
class RequestPage:
    items: tuple[RecoveryRequestView, ...]
    total: int
    limit: int


@dataclass(frozen=True)
class SwitchIntent:
    request_id: str
    intent_seq: int
    resource_kind: str
    action: str
    expected_identity_sha256: str
    actual_identity_sha256: str | None
    result_code: str
    created_at: str
    completed_at: str | None
    step_id: str | None = None

    @property
    def matched(self) -> bool:
        return self.result_code == "verified" and self.actual_identity_sha256 == self.expected_identity_sha256


@dataclass(frozen=True)
class RollbackAttempt:
    request_id: str
    attempt_no: int
    process_instance_id: str
    status: str
    detail_code: str | None
    started_at: str
    deadline_at: str
    finished_at: str | None


@dataclass(frozen=True)
class RetainedPair:
    pair_id: str
    request_id: str
    state: str
    protection_id: str | None
    old_generation_id: str | None
    created_at: str
    activated_at: str | None


@dataclass(frozen=True)
class RetainedPairPage:
    items: tuple[RetainedPair, ...]
    total: int
    limit: int


@dataclass(frozen=True)
class PairRemoval:
    pair_id: str
    request_id: str
    protection_id: str | None
    created_at: str
    requested_at: str
    removed_at: str | None


@dataclass(frozen=True)
class ProtectionArtifact:
    protection_id: str
    request_id: str
    pair_id: str
    state: str
    installation_id: str
    control_id: str
    pre_counter: int
    pre_generation: str
    manifest_sha256: str | None
    database_bytes: int | None
    file_count: int | None
    total_bytes: int | None
    stored_bytes: int | None
    created_at: str
    verified_at: str | None


@dataclass(frozen=True)
class ProtectionArtifactPage:
    items: tuple[ProtectionArtifact, ...]
    total: int
    limit: int


@dataclass(frozen=True)
class InstallRecord:
    state: str
    installation_id: str
    control_id: str
    created_at: str
    initialized_at: str | None


@dataclass(frozen=True)
class GenerationRecord:
    active_generation: str
    active_counter: int
    prepared_generation: str | None
    prepared_counter: int | None
    prepared_at: str | None
    prepared_request_id: str | None
    updated_at: str


@dataclass(frozen=True)
class ControlProbe:
    present: bool
    c7_present: bool
    c8_tables_present: bool
    install: InstallRecord | None
    generation: GenerationRecord | None
    active_request_pending: bool


@dataclass(frozen=True)
class InstallationInspection:
    state: str
    marker_present: bool
    control_present: bool
    c8_tables_present: bool
    pending_fence: str | None
    artifact_count: int
    active_request_pending: bool
    active_db_present: bool
    snapshot: GenerationSnapshot | None


def acceptance_input_digest(
    actor: RecoveryActor,
    *,
    request_id: str,
    review_id: str,
    token_hash: str,
    target_kind: str,
    target_id: str,
    expected_manifest_sha256: str,
    compatibility_digest: str,
    contract_digest: str,
) -> str:
    del request_id  # the request id is the replay key, not part of the input digest
    payload = {
        "actor_user_id": actor.user_id,
        "actor_username": actor.username,
        "actor_auth_version": actor.auth_version,
        "actor_generation": actor.generation,
        "review_id": review_id,
        "token_hash": token_hash,
        "target_kind": target_kind,
        "target_id": target_id,
        "expected_manifest_sha256": expected_manifest_sha256,
        "compatibility_digest": compatibility_digest,
        "contract_digest": contract_digest,
    }
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def recovery_contract_digest(replaced_pair_id: str | None, *, contract: str = CONTRACT_VERSION) -> str:
    """Digest of the announced safety contract, bound to its version and the pair a full store will replace."""
    if replaced_pair_id is not None and not is_hex_id(replaced_pair_id, 32):
        raise ValueError("replaced pair id must be a 32-character lowercase hex id or None")
    if type(contract) is not str or not contract:
        raise ValueError("contract must be a non-empty string")
    payload = {"contract": contract, "replaced_pair_id": replaced_pair_id}
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def plan_descriptor_digest(descriptor: ActivationPlanDescriptor) -> str:
    payload = {
        "plan_kind": descriptor.plan_kind,
        "plan_id": descriptor.plan_id,
        "plan_sha256": descriptor.plan_sha256,
        "byte_length": descriptor.byte_length,
        "binding_digest": descriptor.binding_digest,
    }
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def derive_protection_id(
    *,
    request_id: str,
    installation_id: str,
    control_id: str,
    generation: str,
    counter: int,
) -> str:
    """Deterministic protection-set identifier from server-trusted control facts."""
    payload = {
        "v": 1,
        "kind": "protection",
        "request_id": request_id,
        "installation_id": installation_id,
        "control_id": control_id,
        "generation": generation,
        "counter": counter,
    }
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()[:32]


@dataclass(frozen=True)
class RecoveryArtifactEntry:
    role: str
    kind: str | None
    token: str
    companion: str | None
    newline_alias: bool
    file_type: str
    nlink: int
    device: int
    inode: int
    service_owned: bool


@dataclass(frozen=True)
class RecoveryArtifactScope:
    roles: tuple[str, ...]
    status: str
    device: int | None
    inode: int | None


@dataclass(frozen=True)
class RecoveryArtifactInventory:
    status: str
    scopes: tuple[RecoveryArtifactScope, ...]
    entries: tuple[RecoveryArtifactEntry, ...]
    unknown_reserved_count: int
    digest: str


@dataclass(frozen=True)
class FenceObservation:
    request_id: str
    evidence: RequestFenceEvidence | None


@dataclass(frozen=True)
class ProjectedArtifactEntry:
    entry: RecoveryArtifactEntry
    protection_id: str | None
    classification: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class ArtifactProtectionProjection:
    protection_id: str
    request_id: str
    pair_id: str
    metadata_state: str
    classification: str
    reasons: tuple[str, ...]
    present_roles: tuple[str, ...]
    missing_roles: tuple[str, ...]
    unobserved_roles: tuple[str, ...]
    invalid_roles: tuple[str, ...]


@dataclass(frozen=True)
class ArtifactPairProjection:
    pair_id: str
    request_id: str
    state: str
    protection_id: str | None
    classification: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RecoveryArtifactMetadataProjection:
    snapshot: GenerationSnapshot
    inventory: RecoveryArtifactInventory
    protection_total: int
    pair_total: int
    coverage: str
    coverage_reasons: tuple[str, ...]
    entries: tuple[ProjectedArtifactEntry, ...]
    protections: tuple[ArtifactProtectionProjection, ...]
    pairs: tuple[ArtifactPairProjection, ...]
    digest: str


@dataclass(frozen=True)
class RecoveryArtifactControlMetadata:
    snapshot: GenerationSnapshot
    registry_present: bool
    protections: ProtectionArtifactPage
    pairs: RetainedPairPage
    fences: tuple[FenceObservation, ...]


# --- B audited-reopen anchor-only inspection (S1) --------------------------
AUDIT_ANCHORS_BOUND = "audit_anchors_bound"


@dataclass(frozen=True)
class ProtectionSourceBinding:
    """Immutable, request-independent binding of a protected source to its producer.

    Private control fact only: the producing request, its retained pair and the
    pre-fence counter/generation of the generation the protection was taken from.
    """

    producer_request_id: str
    pair_id: str
    pre_counter: int
    pre_generation: str


@dataclass(frozen=True)
class ProtectionSource:
    """One eligible retained protection offered as a later restore source.

    ``created_at``/``verified_at``/``total_bytes``/``stored_bytes`` are the
    recorded facts of a verified artifact; ``producer_outcome`` is the producing
    request's terminal outcome (``completed`` or ``rolled_back``). Eligible does
    not mean compatible with this app version.
    """

    protection_id: str
    manifest_sha256: str
    producer_request_id: str
    producer_outcome: str
    created_at: str
    verified_at: str
    total_bytes: int
    stored_bytes: int


@dataclass(frozen=True)
class RequestSourceAuthority:
    """Internal immutable request-owned restore source authority.

    Private data, never a token or wire permission. Physical root path and the
    ``(st_dev, st_ino)`` identities stay out of ``repr`` while equality keeps them.
    Full-set sources carry ``protection_binding=None``; a retained protection
    source carries its ``ProtectionSourceBinding``.
    """

    request_id: str
    target_kind: str
    target_id: str
    expected_manifest_sha256: str
    source_pin_id: int
    snapshot: GenerationSnapshot
    phase: str
    root_path: str = field(repr=False)
    root_identity: tuple[int, int] = field(repr=False)
    file_identity: tuple[int, int] = field(repr=False)
    protection_binding: ProtectionSourceBinding | None = None
