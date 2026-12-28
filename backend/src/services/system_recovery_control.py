"""C8 recovery control in the existing external ``control.sqlite3``.

Shares the single physical database and ``owner``/``pin`` tables with C7 full
backups while keeping all C8 state in private ``recovery_*`` tables. Acceptance
of a recovery request, its owner claim and its source-pin transfer are one
SQLite ``BEGIN IMMEDIATE`` transaction.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NoReturn

from src.config import AppConfig
from src.services import system_backup_storage as storage

# The imports above reference the recovery error module directly; keep the
# error constants local so the control module has one closed vocabulary source.
from src.services import system_recovery_errors as errors
from src.services.system_backup_control import claim_owner_row, insert_pin_row
from src.services.system_backup_errors import SYSTEM_BACKUP_BUSY, SystemBackupError
from src.services.system_backup_types import MAX_DB_BYTES, MAX_FILES, MAX_MANIFEST_BYTES, MAX_SET_BYTES
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_types import (
    CALLER_JOURNAL_EVENTS,
    EXPIRED_REVIEW_SWEEP,
    JOURNAL_EVENTS,
    MAX_GLOBAL_REVIEWS,
    MAX_PLAN_BYTES,
    MAX_PROJECTION_PAGE,
    MAX_RETENTION_PAIRS,
    MAX_ROLLBACK_ATTEMPTS,
    MAX_STORED_PAIRS,
    MAX_SWITCH_INTENTS_PER_REQUEST,
    OWNER_RELEASE_PHASES,
    PAIR_STATES,
    PLAN_KINDS,
    PRE_FENCE_PHASES,
    PROTECTION_ARTIFACT_STATES,
    PROOF_MAX_ACTOR_FAILURES,
    PROOF_MAX_INSTALLATION_FAILURES,
    PROOF_WINDOW_SECONDS,
    REQUEST_PHASES,
    RESOURCE_KINDS,
    REVIEW_TTL_SECONDS,
    ROLLBACK_ALLOWED_PHASES,
    ROLLBACK_ATTEMPT_SECONDS,
    ROLLBACK_DETAIL_CODES,
    SWITCH_ACTIONS,
    SWITCH_INTENT_PHASES,
    TARGET_KINDS,
    TERMINAL_PHASES,
    AcceptanceResult,
    ActivationPlanDescriptor,
    ActivationPlanRecord,
    ControlProbe,
    FenceObservation,
    GenerationRecord,
    GenerationSnapshot,
    InstallRecord,
    JournalPage,
    PairRemoval,
    ProofReservation,
    ProtectionArtifact,
    ProtectionArtifactPage,
    ProtectionSource,
    ProtectionSourceBinding,
    RecoveryActor,
    RecoveryArtifactControlMetadata,
    RecoveryJournalEntry,
    RecoveryRequestRecord,
    RecoveryRequestView,
    RecoveryReview,
    RequestFenceEvidence,
    RequestPage,
    RequestSourceAuthority,
    RetainedPair,
    RetainedPairPage,
    ReviewPublication,
    RollbackAttempt,
    SwitchIntent,
    TargetAdminProof,
    acceptance_input_digest,
    derive_protection_id,
    is_hex_id,
    plan_descriptor_digest,
    recovery_contract_digest,
)

logger = logging.getLogger("src.services.system_recovery_control")

_RETAINED_REMOVAL_DETAIL = "较早的回档前保护还没有删除完，暂时不能回档。请重启应用后再试；如仍出现，请联系系统管理员。"

_REQUEST_FENCE_SQL = """
    CREATE TABLE IF NOT EXISTS recovery_request_fence (
        request_id TEXT PRIMARY KEY NOT NULL CHECK (length(request_id) = 32 AND request_id NOT GLOB '*[^0-9a-f]*'),
        installation_id TEXT NOT NULL CHECK (
            typeof(installation_id) = 'text' AND length(installation_id) = 32
            AND installation_id NOT GLOB '*[^0-9a-f]*'
        ),
        control_id TEXT NOT NULL CHECK (
            typeof(control_id) = 'text' AND length(control_id) = 32
            AND control_id NOT GLOB '*[^0-9a-f]*'
        ),
        pre_counter INTEGER NOT NULL CHECK (
            typeof(pre_counter) = 'integer' AND pre_counter >= 0 AND pre_counter <= 9223372036854775806
        ),
        pre_generation TEXT NOT NULL CHECK (
            typeof(pre_generation) = 'text' AND length(pre_generation) = 64
            AND pre_generation NOT GLOB '*[^0-9a-f]*'
        ),
        post_counter INTEGER NOT NULL UNIQUE CHECK (
            typeof(post_counter) = 'integer' AND post_counter >= 1 AND post_counter = pre_counter + 1
        ),
        post_generation TEXT NOT NULL UNIQUE CHECK (
            typeof(post_generation) = 'text' AND length(post_generation) = 64
            AND post_generation NOT GLOB '*[^0-9a-f]*' AND post_generation <> pre_generation
        ),
        committed_at TEXT NOT NULL CHECK (
            typeof(committed_at) = 'text' AND length(committed_at) BETWEEN 1 AND 64
        ),
        FOREIGN KEY (request_id) REFERENCES recovery_request(request_id)
            ON DELETE RESTRICT ON UPDATE RESTRICT
    )
    """
_REQUEST_FENCE_CANONICAL_SQL = " ".join(_REQUEST_FENCE_SQL.replace("IF NOT EXISTS ", "").split())
_REQUEST_FENCE_AUTOINDEXES = frozenset(
    {
        "sqlite_autoindex_recovery_request_fence_1",
        "sqlite_autoindex_recovery_request_fence_2",
        "sqlite_autoindex_recovery_request_fence_3",
    }
)
_MAX_FENCE_COUNTER = 9223372036854775806
_PROTECTION_ARTIFACT_SQL = """
    CREATE TABLE IF NOT EXISTS recovery_protection_artifact (
        protection_id TEXT PRIMARY KEY NOT NULL CHECK (
            typeof(protection_id) = 'text' AND length(protection_id) = 32
            AND protection_id NOT GLOB '*[^0-9a-f]*'
        ),
        request_id TEXT NOT NULL UNIQUE CHECK (
            typeof(request_id) = 'text' AND length(request_id) = 32
            AND request_id NOT GLOB '*[^0-9a-f]*'
        ),
        pair_id TEXT NOT NULL UNIQUE CHECK (
            typeof(pair_id) = 'text' AND length(pair_id) = 32
            AND pair_id NOT GLOB '*[^0-9a-f]*'
        ),
        state TEXT NOT NULL CHECK (
            typeof(state) = 'text' AND state IN ('intent','verified')
        ),
        installation_id TEXT NOT NULL CHECK (
            typeof(installation_id) = 'text' AND length(installation_id) = 32
            AND installation_id NOT GLOB '*[^0-9a-f]*'
        ),
        control_id TEXT NOT NULL CHECK (
            typeof(control_id) = 'text' AND length(control_id) = 32
            AND control_id NOT GLOB '*[^0-9a-f]*'
        ),
        pre_counter INTEGER NOT NULL CHECK (
            typeof(pre_counter) = 'integer' AND pre_counter >= 0 AND pre_counter < 9223372036854775806
        ),
        pre_generation TEXT NOT NULL CHECK (
            typeof(pre_generation) = 'text' AND length(pre_generation) = 64
            AND pre_generation NOT GLOB '*[^0-9a-f]*'
        ),
        manifest_sha256 TEXT CHECK (
            manifest_sha256 IS NULL OR (
                typeof(manifest_sha256) = 'text' AND length(manifest_sha256) = 64
                AND manifest_sha256 NOT GLOB '*[^0-9a-f]*'
            )
        ),
        database_bytes INTEGER CHECK (
            database_bytes IS NULL OR (
                typeof(database_bytes) = 'integer' AND database_bytes > 0 AND database_bytes <= 8589934592
            )
        ),
        file_count INTEGER CHECK (
            file_count IS NULL OR (
                typeof(file_count) = 'integer' AND file_count >= 0 AND file_count <= 100000
            )
        ),
        total_bytes INTEGER CHECK (
            total_bytes IS NULL OR (
                typeof(total_bytes) = 'integer' AND total_bytes > 0 AND total_bytes <= 17179869184
            )
        ),
        stored_bytes INTEGER CHECK (
            stored_bytes IS NULL OR (
                typeof(stored_bytes) = 'integer' AND stored_bytes > 0 AND stored_bytes <= 17196646400
            )
        ),
        created_at TEXT NOT NULL CHECK (
            typeof(created_at) = 'text' AND length(created_at) BETWEEN 1 AND 64
        ),
        verified_at TEXT CHECK (
            verified_at IS NULL OR (
                typeof(verified_at) = 'text' AND length(verified_at) BETWEEN 1 AND 64
            )
        ),
        CHECK (
            (
                state = 'intent' AND manifest_sha256 IS NULL AND database_bytes IS NULL
                AND file_count IS NULL AND total_bytes IS NULL AND stored_bytes IS NULL
                AND verified_at IS NULL
            ) OR (
                state = 'verified' AND manifest_sha256 IS NOT NULL AND database_bytes IS NOT NULL
                AND file_count IS NOT NULL AND total_bytes IS NOT NULL AND stored_bytes IS NOT NULL
                AND verified_at IS NOT NULL
                AND database_bytes <= total_bytes AND total_bytes <= 17179869184
                AND stored_bytes > total_bytes AND stored_bytes - total_bytes <= 16777216
                AND (file_count > 0 OR total_bytes = database_bytes)
            )
        ),
        FOREIGN KEY (request_id) REFERENCES recovery_request(request_id)
            ON DELETE RESTRICT ON UPDATE RESTRICT,
        FOREIGN KEY (pair_id) REFERENCES recovery_retained_pair(pair_id)
            ON DELETE RESTRICT ON UPDATE RESTRICT
    )
    """
_PROTECTION_ARTIFACT_CANONICAL_SQL = " ".join(_PROTECTION_ARTIFACT_SQL.replace("IF NOT EXISTS ", "").split())
_PROTECTION_ARTIFACT_AUTOINDEXES = frozenset(
    {
        "sqlite_autoindex_recovery_protection_artifact_1",
        "sqlite_autoindex_recovery_protection_artifact_2",
        "sqlite_autoindex_recovery_protection_artifact_3",
    }
)
_PAIR_REMOVAL_SQL = """
    CREATE TABLE IF NOT EXISTS recovery_pair_removal (
        pair_id TEXT PRIMARY KEY NOT NULL CHECK (
            typeof(pair_id) = 'text' AND length(pair_id) = 32
            AND pair_id NOT GLOB '*[^0-9a-f]*'
        ),
        request_id TEXT NOT NULL UNIQUE CHECK (
            typeof(request_id) = 'text' AND length(request_id) = 32
            AND request_id NOT GLOB '*[^0-9a-f]*'
        ),
        protection_id TEXT UNIQUE CHECK (
            protection_id IS NULL OR (
                typeof(protection_id) = 'text' AND length(protection_id) = 32
                AND protection_id NOT GLOB '*[^0-9a-f]*'
            )
        ),
        created_at TEXT NOT NULL CHECK (
            typeof(created_at) = 'text' AND length(created_at) BETWEEN 1 AND 64
        ),
        requested_at TEXT NOT NULL CHECK (
            typeof(requested_at) = 'text' AND length(requested_at) BETWEEN 1 AND 64
        ),
        removed_at TEXT CHECK (
            removed_at IS NULL OR (
                typeof(removed_at) = 'text' AND length(removed_at) BETWEEN 1 AND 64
            )
        ),
        FOREIGN KEY (request_id) REFERENCES recovery_request(request_id)
            ON DELETE RESTRICT ON UPDATE RESTRICT
    )
    """
_PAIR_REMOVAL_CANONICAL_SQL = " ".join(_PAIR_REMOVAL_SQL.replace("IF NOT EXISTS ", "").split())
_PAIR_REMOVAL_AUTOINDEXES = frozenset(
    {
        "sqlite_autoindex_recovery_pair_removal_1",
        "sqlite_autoindex_recovery_pair_removal_2",
        "sqlite_autoindex_recovery_pair_removal_3",
    }
)
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")
_PRE_SEQUENCE = ("accepted", "admission_closed", "quiescent", "protection_verified", "staged_verified")
_PRE_ONLY_PHASES = frozenset({*_PRE_SEQUENCE, "aborted_before_switch"})
_POST_ONLY_PHASES = frozenset(
    {"auth_fenced", "switching", "verifying", "rolling_back", "completed", "rolled_back", "blocked"}
)

_C8_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS recovery_install (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        state TEXT NOT NULL CHECK (state IN ('prepared','initialized')),
        installation_id TEXT NOT NULL,
        control_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        initialized_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_generation (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        active_generation TEXT NOT NULL,
        active_counter INTEGER NOT NULL CHECK (active_counter >= 0),
        prepared_generation TEXT,
        prepared_counter INTEGER,
        prepared_at TEXT,
        prepared_request_id TEXT,
        updated_at TEXT NOT NULL,
        CHECK (
            (prepared_generation IS NULL AND prepared_counter IS NULL AND prepared_at IS NULL)
            OR (prepared_generation IS NOT NULL AND prepared_counter IS NOT NULL AND prepared_at IS NOT NULL)
        ),
        CHECK (prepared_request_id IS NULL OR prepared_generation IS NOT NULL)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_review (
        review_id TEXT PRIMARY KEY,
        actor_user_id INTEGER NOT NULL,
        actor_username TEXT NOT NULL,
        actor_auth_version INTEGER NOT NULL,
        generation TEXT NOT NULL,
        target_kind TEXT NOT NULL,
        target_id TEXT NOT NULL,
        expected_manifest_sha256 TEXT NOT NULL,
        compatibility_digest TEXT NOT NULL,
        contract_digest TEXT NOT NULL,
        target_admin_user_id INTEGER NOT NULL,
        target_admin_username TEXT NOT NULL,
        proof_verified_at TEXT NOT NULL,
        token_hash TEXT NOT NULL,
        pin_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_request (
        request_id TEXT PRIMARY KEY,
        review_id TEXT NOT NULL,
        actor_user_id INTEGER NOT NULL,
        actor_username TEXT NOT NULL,
        actor_auth_version INTEGER NOT NULL,
        generation TEXT NOT NULL,
        target_kind TEXT NOT NULL,
        target_id TEXT NOT NULL,
        expected_manifest_sha256 TEXT NOT NULL,
        compatibility_digest TEXT NOT NULL,
        contract_digest TEXT NOT NULL,
        target_admin_user_id INTEGER NOT NULL,
        target_admin_username TEXT NOT NULL,
        proof_verified_at TEXT NOT NULL,
        input_hash TEXT NOT NULL,
        source_pin_id INTEGER NOT NULL,
        phase TEXT NOT NULL,
        outcome TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_journal (
        request_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        event_code TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        PRIMARY KEY (request_id, seq)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_plan (
        request_id TEXT NOT NULL,
        plan_kind TEXT NOT NULL CHECK (plan_kind IN ('target','rollback')),
        plan_id TEXT NOT NULL UNIQUE,
        plan_sha256 TEXT NOT NULL,
        byte_length INTEGER NOT NULL,
        binding_digest TEXT NOT NULL,
        descriptor_sha256 TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (request_id, plan_kind)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_switch_intent (
        request_id TEXT NOT NULL,
        intent_seq INTEGER NOT NULL,
        resource_kind TEXT NOT NULL,
        action TEXT NOT NULL,
        expected_identity_sha256 TEXT NOT NULL,
        actual_identity_sha256 TEXT,
        result_code TEXT NOT NULL,
        created_at TEXT NOT NULL,
        completed_at TEXT,
        step_id TEXT,
        PRIMARY KEY (request_id, intent_seq)
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS recovery_switch_intent_step
        ON recovery_switch_intent(request_id, step_id) WHERE step_id IS NOT NULL
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_attempt (
        request_id TEXT NOT NULL,
        attempt_no INTEGER NOT NULL,
        process_instance_id TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL,
        detail_code TEXT,
        started_at TEXT NOT NULL,
        deadline_at TEXT NOT NULL,
        finished_at TEXT,
        PRIMARY KEY (request_id, attempt_no)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_retained_pair (
        pair_id TEXT PRIMARY KEY,
        request_id TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL CHECK (state IN ('incomplete','active')),
        protection_id TEXT,
        old_generation_id TEXT,
        created_at TEXT NOT NULL,
        activated_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recovery_proof_attempt (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_user_id INTEGER NOT NULL,
        occurred_epoch INTEGER NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('reserved','failed'))
    )
    """,
    _REQUEST_FENCE_SQL,
)

_PHASE_TRANSITIONS = {
    "accepted": {"admission_closed", "aborted_before_switch"},
    "admission_closed": {"quiescent", "aborted_before_switch"},
    "quiescent": {"protection_verified", "aborted_before_switch"},
    "protection_verified": {"staged_verified", "aborted_before_switch"},
    "staged_verified": {"aborted_before_switch"},
    "auth_fenced": {"switching"},
    "switching": {"verifying"},
    "verifying": {"completed"},
}
_TERMINAL_OUTCOME = {
    "completed": "completed",
    "aborted_before_switch": "aborted_before_switch",
    "rolled_back": "rolled_back",
    "blocked": "blocked",
    "rolling_back": "rollback_pending_restart",
}
_C7_TABLES = frozenset({"policy", "run", "owner", "due", "set_catalog", "pin", "tombstone"})
_CONTROL_COMPANIONS = ("-wal", "-shm", "-journal")
_PROCESS_INSTANCE_ID = secrets.token_hex(16)


def current_process_instance_id() -> str:
    """Process-local boot identity used for rollback attempt binding."""
    return _PROCESS_INSTANCE_ID


def _commit(connection: sqlite3.Connection) -> None:
    connection.execute("COMMIT")


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _ensure_schema(connection: sqlite3.Connection) -> None:
    for statement in _C8_SCHEMA_STATEMENTS:
        connection.execute(statement)


def _invalid(detail: str = "恢复操作参数不合法") -> SystemRecoveryError:
    return errors.invalid_input(detail)


def _not_found(detail: str = "恢复请求不存在") -> SystemRecoveryError:
    return errors.not_found(detail)


def _stale(detail: str = "恢复状态已变化，请重新获取后再操作") -> SystemRecoveryError:
    return errors.stale_state(detail)


def _busy(detail: str = "已有恢复或备份操作正在进行") -> SystemRecoveryError:
    return errors.busy(detail)


def _store_invalid(detail: str = "恢复控制存储不可用，请联系管理员") -> SystemRecoveryError:
    return errors.storage_invalid(detail)


def _history_unavailable(detail: str = "恢复代际历史记录不可用") -> SystemRecoveryError:
    return errors.history_unavailable(detail)


def _valid_timestamp(value: object) -> bool:
    if type(value) is not str or not 1 <= len(value) <= 64:
        return False
    if _TIMESTAMP_RE.fullmatch(value) is None:
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _not_initialized() -> SystemRecoveryError:
    return errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_NOT_INITIALIZED, "系统恢复尚未初始化", 409)


def _validate_actor(actor: RecoveryActor) -> None:
    if type(actor) is not RecoveryActor:
        raise _invalid()
    if type(actor.user_id) is not int or actor.user_id <= 0:
        raise _invalid()
    if type(actor.username) is not str or not 1 <= len(actor.username) <= 150:
        raise _invalid()
    if type(actor.auth_version) is not int or actor.auth_version < 0:
        raise _invalid()
    if type(actor.generation) is not str or not is_hex_id(actor.generation, 64):
        raise _invalid()


def _validate_proof(proof: TargetAdminProof) -> None:
    if not isinstance(proof, TargetAdminProof):
        raise _invalid()
    if type(proof.target_user_id) is not int or proof.target_user_id <= 0:
        raise _invalid()
    if not isinstance(proof.target_username, str) or not 1 <= len(proof.target_username) <= 150:
        raise _invalid()
    if not isinstance(proof.verified_at, str) or not 1 <= len(proof.verified_at) <= 64:
        raise _invalid()


def _validate_hex(value: object, length: int) -> None:
    if type(value) is not str or not is_hex_id(value, length):
        raise _invalid()


def _validate_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= MAX_PROJECTION_PAGE:
        raise _invalid("分页参数不合法")


def _validate_target_fields(
    target_kind: str,
    target_id: str,
    expected_manifest_sha256: str,
    compatibility_digest: str,
    contract_digest: str,
) -> None:
    if type(target_kind) is not str or target_kind not in TARGET_KINDS:
        raise _invalid()
    _validate_hex(target_id, 32)
    _validate_hex(expected_manifest_sha256, 64)
    _validate_hex(compatibility_digest, 64)
    _validate_hex(contract_digest, 64)


def _source_pin_key(target_kind: str, target_id: str) -> str:
    """Durable pin key: raw set id for full_set, ``protection:<id>`` otherwise."""
    if target_kind == "protection":
        return "protection:" + target_id
    return target_id


class _ProtectionIneligible(Exception):
    """Internal non-error marker: a source that fails eligibility; listing skips it."""


def _raise_protection_ineligible() -> NoReturn:
    raise _ProtectionIneligible()


def _protection_metrics_valid(
    database_bytes: object,
    file_count: object,
    total_bytes: object,
    stored_bytes: object,
) -> bool:
    if type(database_bytes) is not int or not 0 < database_bytes <= MAX_DB_BYTES:
        return False
    if type(file_count) is not int or not 0 <= file_count <= MAX_FILES:
        return False
    if type(total_bytes) is not int or not database_bytes <= total_bytes <= MAX_SET_BYTES:
        return False
    if type(stored_bytes) is not int or not 0 < stored_bytes - total_bytes <= MAX_MANIFEST_BYTES:
        return False
    if file_count == 0 and total_bytes != database_bytes:
        return False
    return True


def _retained_pair_binding_valid(row: sqlite3.Row) -> bool:
    pair_id = row["pair_id"]
    request_id = row["request_id"]
    state = row["state"]
    if not is_hex_id(pair_id, 32) or not is_hex_id(request_id, 32) or state not in PAIR_STATES:
        return False
    if not _valid_timestamp(row["created_at"]):
        return False
    protection_id = row["protection_id"]
    old_generation_id = row["old_generation_id"]
    activated_at = row["activated_at"]
    if state == "incomplete":
        return protection_id is None and old_generation_id is None and activated_at is None
    return is_hex_id(protection_id, 32) and is_hex_id(old_generation_id, 32) and _valid_timestamp(activated_at)


def _protection_artifact_from_rows(
    row: sqlite3.Row,
    request_row: sqlite3.Row,
    install_row: sqlite3.Row,
    pair_row: sqlite3.Row,
) -> ProtectionArtifact:
    protection_id = row["protection_id"]
    request_id = row["request_id"]
    pair_id = row["pair_id"]
    state = row["state"]
    installation_id = row["installation_id"]
    control_id = row["control_id"]
    pre_counter = row["pre_counter"]
    pre_generation = row["pre_generation"]
    manifest_sha256 = row["manifest_sha256"]
    database_bytes = row["database_bytes"]
    file_count = row["file_count"]
    total_bytes = row["total_bytes"]
    stored_bytes = row["stored_bytes"]
    created_at = row["created_at"]
    verified_at = row["verified_at"]
    if not is_hex_id(protection_id, 32) or not is_hex_id(request_id, 32) or not is_hex_id(pair_id, 32):
        raise _store_invalid()
    if state not in PROTECTION_ARTIFACT_STATES:
        raise _store_invalid()
    if not is_hex_id(installation_id, 32) or installation_id != install_row["installation_id"]:
        raise _store_invalid()
    if not is_hex_id(control_id, 32) or control_id != install_row["control_id"]:
        raise _store_invalid()
    if type(pre_counter) is not int or not 0 <= pre_counter < _MAX_FENCE_COUNTER:
        raise _store_invalid()
    if not is_hex_id(pre_generation, 64):
        raise _store_invalid()
    if not is_hex_id(request_row["generation"], 64) or pre_generation != request_row["generation"]:
        raise _store_invalid()
    if request_row["request_id"] != request_id:
        raise _store_invalid()
    if (
        pair_row["pair_id"] != pair_id
        or pair_row["request_id"] != request_id
        or not _retained_pair_binding_valid(pair_row)
    ):
        raise _store_invalid()
    if pair_row["state"] == "active" and pair_row["protection_id"] != protection_id:
        raise _store_invalid()
    derived = derive_protection_id(
        request_id=request_id,
        installation_id=installation_id,
        control_id=control_id,
        generation=pre_generation,
        counter=pre_counter,
    )
    if protection_id != derived:
        raise _store_invalid()
    if not _valid_timestamp(created_at):
        raise _store_invalid()
    if state == "intent":
        if any(
            value is not None
            for value in (
                manifest_sha256,
                database_bytes,
                file_count,
                total_bytes,
                stored_bytes,
                verified_at,
            )
        ):
            raise _store_invalid()
    else:
        if not is_hex_id(manifest_sha256, 64):
            raise _store_invalid()
        if not _protection_metrics_valid(database_bytes, file_count, total_bytes, stored_bytes):
            raise _store_invalid()
        if not _valid_timestamp(verified_at):
            raise _store_invalid()
    return ProtectionArtifact(
        protection_id=protection_id,
        request_id=request_id,
        pair_id=pair_id,
        state=state,
        installation_id=installation_id,
        control_id=control_id,
        pre_counter=pre_counter,
        pre_generation=pre_generation,
        manifest_sha256=manifest_sha256,
        database_bytes=database_bytes,
        file_count=file_count,
        total_bytes=total_bytes,
        stored_bytes=stored_bytes,
        created_at=created_at,
        verified_at=verified_at,
    )


class SystemRecoveryControl:
    """Recovery control operations bound to the pinned C7 control database."""

    def __init__(self, config: AppConfig, *, clock: Callable[[], datetime] | None = None) -> None:
        self._config = config
        self._clock = clock
        self._root = Path(os.path.abspath(config.system_backup_root))
        self._closed = False

    def close(self) -> None:
        self._closed = True

    def _assert_open(self) -> None:
        if self._closed:
            raise _store_invalid()

    def _now_dt(self) -> datetime:
        value = datetime.now(timezone.utc) if self._clock is None else self._clock()
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(microsecond=0)

    def _now(self) -> str:
        return _iso(self._now_dt())

    @contextmanager
    def _connect(self, *, write: bool) -> Iterator[sqlite3.Connection]:
        with self._connect_identified(write=write) as (connection, _root_identity, _file_identity):
            yield connection

    @contextmanager
    def _connect_identified(
        self,
        *,
        write: bool,
        expected_root_identity: tuple[int, int] | None = None,
        expected_file_identity: tuple[int, int] | None = None,
    ) -> Iterator[tuple[sqlite3.Connection, tuple[int, int], tuple[int, int]]]:
        self._assert_open()
        try:
            with storage.pinned_control_database(
                self._root,
                expected_root_identity=expected_root_identity,
                expected_file_identity=expected_file_identity,
                create=False,
            ) as pinned:
                connection = sqlite3.connect(pinned.path, timeout=10.0, isolation_level=None)
                try:
                    connection.row_factory = sqlite3.Row
                    connection.execute("PRAGMA journal_mode = WAL")
                    connection.execute("PRAGMA synchronous = FULL")
                    connection.execute("PRAGMA foreign_keys = ON")
                    connection.execute("PRAGMA busy_timeout = 10000")
                    if connection.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                        raise sqlite3.OperationalError("journal_mode")
                    if int(connection.execute("PRAGMA synchronous").fetchone()[0]) != 2:
                        raise sqlite3.OperationalError("synchronous")
                    connection.execute("BEGIN IMMEDIATE;" if write else "BEGIN;")
                    try:
                        yield connection, pinned.root_identity, pinned.file_identity
                    except BaseException:
                        try:
                            connection.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                        raise
                    try:
                        _commit(connection)
                    except BaseException as exc:
                        try:
                            connection.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                        raise _outcome_unknown() from exc
                finally:
                    connection.close()
        except SystemRecoveryError:
            raise
        except SystemBackupError as exc:
            if exc.code == SYSTEM_BACKUP_BUSY:
                raise _busy() from exc
            raise _store_invalid() from exc
        except sqlite3.Error as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                raise _busy() from exc
            raise _store_invalid() from exc
        except (OSError, ValueError) as exc:
            raise _store_invalid() from exc

    # --- low-level record readers ----------------------------------------

    def _plans_ready_in(self, connection: sqlite3.Connection, request_id: str) -> bool:
        rows = connection.execute("SELECT plan_kind FROM recovery_plan WHERE request_id = ?", (request_id,)).fetchall()
        kinds = {row["plan_kind"] for row in rows}
        if plans_complete(kinds):
            return True
        raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_PLAN_REQUIRED, "恢复前必须固定目标与回滚激活计划", 409)

    def _request_exists(self, connection: sqlite3.Connection, request_id: str) -> None:
        if connection.execute("SELECT 1 FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone() is None:
            raise _not_found()

    def _request_row(self, connection: sqlite3.Connection, request_id: str) -> sqlite3.Row:
        row = connection.execute("SELECT * FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()
        if row is None:
            raise _not_found()
        return row

    def _request_view(self, connection: sqlite3.Connection, row: sqlite3.Row) -> RecoveryRequestView:
        used = connection.execute(
            "SELECT COUNT(*) AS n FROM recovery_attempt WHERE request_id = ?", (row["request_id"],)
        ).fetchone()["n"]
        return RecoveryRequestView(
            request_id=row["request_id"],
            actor_user_id=row["actor_user_id"],
            actor_username=row["actor_username"],
            actor_auth_version=row["actor_auth_version"],
            generation=row["generation"],
            target_kind=row["target_kind"],
            target_id=row["target_id"],
            expected_manifest_sha256=row["expected_manifest_sha256"],
            compatibility_digest=row["compatibility_digest"],
            contract_digest=row["contract_digest"],
            phase=row["phase"],
            outcome=row["outcome"],
            rollback_attempts_used=used,
            rollback_attempts_remaining=max(0, MAX_ROLLBACK_ATTEMPTS - used),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _record_from_row(self, connection: sqlite3.Connection, row: sqlite3.Row) -> RecoveryRequestRecord:
        return RecoveryRequestRecord(
            view=self._request_view(connection, row),
            review_id=row["review_id"],
            input_hash=row["input_hash"],
            source_pin_id=row["source_pin_id"],
        )

    def _append_journal_in(
        self, connection: sqlite3.Connection, request_id: str, event_code: str, occurred_at: str
    ) -> None:
        if event_code not in JOURNAL_EVENTS:
            raise _invalid("未知的恢复日志事件")
        seq = connection.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS next FROM recovery_journal WHERE request_id = ?",
            (request_id,),
        ).fetchone()["next"]
        connection.execute(
            "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at) VALUES(?,?,?,?)",
            (request_id, seq, event_code, occurred_at),
        )

    def _review_row(self, row: sqlite3.Row) -> RecoveryReview:
        return RecoveryReview(
            review_id=row["review_id"],
            actor_user_id=row["actor_user_id"],
            actor_username=row["actor_username"],
            actor_auth_version=row["actor_auth_version"],
            generation=row["generation"],
            target_kind=row["target_kind"],
            target_id=row["target_id"],
            expected_manifest_sha256=row["expected_manifest_sha256"],
            compatibility_digest=row["compatibility_digest"],
            contract_digest=row["contract_digest"],
            proof=TargetAdminProof(
                target_user_id=row["target_admin_user_id"],
                target_username=row["target_admin_username"],
                verified_at=row["proof_verified_at"],
            ),
            pin_id=row["pin_id"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
        )

    # --- proof failure rate gate -----------------------------------------
    #
    # Reservations and persisted failures are counted together within the
    # sliding window, so in-flight or lost reservations remain conservatively
    # occupied until they complete, fail, or expire.

    def _sweep_proof_in(self, connection: sqlite3.Connection, cutoff: int) -> None:
        connection.execute("DELETE FROM recovery_proof_attempt WHERE occurred_epoch <= ?", (cutoff,))

    def _proof_gate_in(self, connection: sqlite3.Connection, actor_user_id: int, cutoff: int) -> None:
        actor_count = connection.execute(
            "SELECT COUNT(*) AS n FROM recovery_proof_attempt WHERE actor_user_id = ? AND occurred_epoch > ?",
            (actor_user_id, cutoff),
        ).fetchone()["n"]
        total_count = connection.execute(
            "SELECT COUNT(*) AS n FROM recovery_proof_attempt WHERE occurred_epoch > ?",
            (cutoff,),
        ).fetchone()["n"]
        if actor_count >= PROOF_MAX_ACTOR_FAILURES or total_count >= PROOF_MAX_INSTALLATION_FAILURES:
            raise errors.SystemRecoveryError(
                errors.SYSTEM_RECOVERY_PROOF_LIMIT, "管理员密码验证失败次数过多，请稍后重试", 429
            )

    def check_proof_allowed(self, actor_user_id: int) -> None:
        """Advisory pre-check only; atomic admission is ``reserve_proof_attempt``."""
        if type(actor_user_id) is not int or actor_user_id <= 0:
            raise _invalid()
        now_epoch = int(self._now_dt().timestamp())
        cutoff = now_epoch - PROOF_WINDOW_SECONDS
        with self._connect(write=True) as connection:
            self._sweep_proof_in(connection, cutoff)
            self._proof_gate_in(connection, actor_user_id, cutoff)

    def reserve_proof_attempt(self, actor_user_id: int) -> ProofReservation:
        """Atomically reserve one persisted proof-attempt slot or raise PROOF_LIMIT."""
        if type(actor_user_id) is not int or actor_user_id <= 0:
            raise _invalid()
        now_dt = self._now_dt()
        now = _iso(now_dt)
        expires = _iso(now_dt + timedelta(seconds=PROOF_WINDOW_SECONDS))
        now_epoch = int(now_dt.timestamp())
        cutoff = now_epoch - PROOF_WINDOW_SECONDS
        with self._connect(write=True) as connection:
            self._sweep_proof_in(connection, cutoff)
            self._proof_gate_in(connection, actor_user_id, cutoff)
            cursor = connection.execute(
                "INSERT INTO recovery_proof_attempt(actor_user_id, occurred_epoch, state) VALUES(?,?,'reserved')",
                (actor_user_id, now_epoch),
            )
            return ProofReservation(
                reservation_id=int(cursor.lastrowid),
                actor_user_id=actor_user_id,
                reserved_at=now,
                expires_at=expires,
            )

    def _proof_reservation_row_in(
        self, connection: sqlite3.Connection, reservation_id: int, actor_user_id: int, cutoff: int
    ) -> sqlite3.Row:
        if (
            type(reservation_id) is not int
            or reservation_id <= 0
            or type(actor_user_id) is not int
            or actor_user_id <= 0
        ):
            raise _invalid()
        self._sweep_proof_in(connection, cutoff)
        row = connection.execute("SELECT * FROM recovery_proof_attempt WHERE id = ?", (reservation_id,)).fetchone()
        if (
            row is None
            or row["actor_user_id"] != actor_user_id
            or row["state"] != "reserved"
            or row["occurred_epoch"] <= cutoff
        ):
            raise _stale("管理员密码验证尝试已失效")
        return row

    def release_proof_reservation(self, reservation_id: int, *, actor_user_id: int) -> None:
        """Release one successful proof reservation inside its bounded window."""
        cutoff = int(self._now_dt().timestamp()) - PROOF_WINDOW_SECONDS
        with self._connect(write=True) as connection:
            self._proof_reservation_row_in(connection, reservation_id, actor_user_id, cutoff)
            connection.execute(
                "DELETE FROM recovery_proof_attempt WHERE id = ? AND actor_user_id = ? AND state = 'reserved'",
                (reservation_id, actor_user_id),
            )

    def complete_proof_failure(self, reservation_id: int, *, actor_user_id: int) -> None:
        """Persist a completed failed proof attempt inside its bounded window."""
        cutoff = int(self._now_dt().timestamp()) - PROOF_WINDOW_SECONDS
        with self._connect(write=True) as connection:
            self._proof_reservation_row_in(connection, reservation_id, actor_user_id, cutoff)
            connection.execute(
                "UPDATE recovery_proof_attempt SET state = 'failed'"
                " WHERE id = ? AND actor_user_id = ? AND state = 'reserved'",
                (reservation_id, actor_user_id),
            )

    def record_proof_failure(self, actor_user_id: int) -> None:
        """Persist one failed attempt (legacy advisory recorder; no admission gate).

        D must use ``reserve_proof_attempt`` as the atomic security gate.
        """
        if type(actor_user_id) is not int or actor_user_id <= 0:
            raise _invalid()
        now_epoch = int(self._now_dt().timestamp())
        cutoff = now_epoch - PROOF_WINDOW_SECONDS
        with self._connect(write=True) as connection:
            self._sweep_proof_in(connection, cutoff)
            connection.execute(
                "INSERT INTO recovery_proof_attempt(actor_user_id, occurred_epoch, state) VALUES(?,?,'failed')",
                (actor_user_id, now_epoch),
            )

    # --- reviews ----------------------------------------------------------

    def _release_review_pin_in(self, connection: sqlite3.Connection, pin_id: int) -> None:
        connection.execute(
            "DELETE FROM pin WHERE pin_id = ? AND purpose = 'recovery_review'"
            " AND NOT EXISTS (SELECT 1 FROM recovery_request r WHERE r.source_pin_id = pin.pin_id)",
            (pin_id,),
        )

    def _sweep_expired_in(self, connection: sqlite3.Connection, now: str, limit: int) -> int:
        rows = connection.execute(
            "SELECT review_id, pin_id FROM recovery_review WHERE expires_at <= ?"
            " ORDER BY expires_at, review_id LIMIT ?",
            (now, limit),
        ).fetchall()
        for row in rows:
            connection.execute("DELETE FROM recovery_review WHERE review_id = ?", (row["review_id"],))
            self._release_review_pin_in(connection, row["pin_id"])
        return len(rows)

    def sweep_expired_reviews(self) -> int:
        now = self._now()
        with self._connect(write=True) as connection:
            return self._sweep_expired_in(connection, now, EXPIRED_REVIEW_SWEEP)

    def publish_review(
        self,
        actor: RecoveryActor,
        *,
        target_kind: str,
        target_id: str,
        expected_manifest_sha256: str,
        compatibility_digest: str,
        contract_digest: str,
        proof: TargetAdminProof,
    ) -> ReviewPublication:
        _validate_actor(actor)
        _validate_target_fields(target_kind, target_id, expected_manifest_sha256, compatibility_digest, contract_digest)
        _validate_proof(proof)
        now_dt = self._now_dt()
        now = _iso(now_dt)
        expires = _iso(now_dt + timedelta(seconds=REVIEW_TTL_SECONDS))
        token = secrets.token_hex(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        review_id = secrets.token_hex(16)
        with self._connect(write=True) as connection:
            self._require_initialized_generation_in(connection, actor.generation)
            self._source_admission_in(
                connection,
                target_kind,
                target_id,
                expected_manifest_sha256,
                unavailable=lambda: _not_found(
                    "恢复前保护不可用" if target_kind == "protection" else "恢复目标备份集不可用"
                ),
            )
            self._sweep_expired_in(connection, now, EXPIRED_REVIEW_SWEEP)
            old_rows = connection.execute(
                "SELECT review_id, pin_id FROM recovery_review WHERE actor_user_id = ?",
                (actor.user_id,),
            ).fetchall()
            for old in old_rows:
                connection.execute("DELETE FROM recovery_review WHERE review_id = ?", (old["review_id"],))
                self._release_review_pin_in(connection, old["pin_id"])
            count = connection.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"]
            if count >= MAX_GLOBAL_REVIEWS:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REVIEW_LIMIT, "恢复确认数量已达上限，请稍后重试", 429
                )
            pin_id = insert_pin_row(
                connection,
                set_id=_source_pin_key(target_kind, target_id),
                purpose="recovery_review",
                created_at=now,
            )
            connection.execute(
                "INSERT INTO recovery_review(review_id,actor_user_id,actor_username,actor_auth_version,"
                "generation,target_kind,target_id,expected_manifest_sha256,compatibility_digest,"
                "contract_digest,target_admin_user_id,target_admin_username,proof_verified_at,"
                "token_hash,pin_id,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    review_id,
                    actor.user_id,
                    actor.username,
                    actor.auth_version,
                    actor.generation,
                    target_kind,
                    target_id,
                    expected_manifest_sha256,
                    compatibility_digest,
                    contract_digest,
                    proof.target_user_id,
                    proof.target_username,
                    proof.verified_at,
                    token_hash,
                    pin_id,
                    now,
                    expires,
                ),
            )
            return ReviewPublication(
                review=RecoveryReview(
                    review_id=review_id,
                    actor_user_id=actor.user_id,
                    actor_username=actor.username,
                    actor_auth_version=actor.auth_version,
                    generation=actor.generation,
                    target_kind=target_kind,
                    target_id=target_id,
                    expected_manifest_sha256=expected_manifest_sha256,
                    compatibility_digest=compatibility_digest,
                    contract_digest=contract_digest,
                    proof=proof,
                    pin_id=pin_id,
                    created_at=now,
                    expires_at=expires,
                ),
                token=token,
            )

    def cancel_review(self, review_id: str, actor: RecoveryActor) -> bool:
        _validate_actor(actor)
        _validate_hex(review_id, 32)
        with self._connect(write=True) as connection:
            row = connection.execute("SELECT * FROM recovery_review WHERE review_id = ?", (review_id,)).fetchone()
            if row is None:
                return False
            if (
                row["actor_user_id"] != actor.user_id
                or row["actor_username"] != actor.username
                or row["actor_auth_version"] != actor.auth_version
                or row["generation"] != actor.generation
            ):
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认与当前管理员不匹配", 409
                )
            connection.execute("DELETE FROM recovery_review WHERE review_id = ?", (review_id,))
            self._release_review_pin_in(connection, row["pin_id"])
            return True

    # --- acceptance transaction ------------------------------------------

    def _require_initialized_generation_in(self, connection: sqlite3.Connection, expected_generation: str) -> None:
        install = connection.execute("SELECT * FROM recovery_install WHERE id = 1").fetchone()
        generation = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
        if install is None or generation is None or install["state"] != "initialized":
            raise _not_initialized()
        if generation["active_generation"] != expected_generation:
            raise errors.SystemRecoveryError(
                errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
                "系统恢复代际已变化，请重新确认后再操作",
                409,
            )

    def accept_request(
        self,
        actor: RecoveryActor,
        *,
        request_id: str,
        review_id: str,
        token: str,
        target_kind: str,
        target_id: str,
        expected_manifest_sha256: str,
        compatibility_digest: str,
        contract_digest: str,
    ) -> AcceptanceResult:
        _validate_actor(actor)
        _validate_hex(request_id, 32)
        _validate_hex(review_id, 32)
        if not isinstance(token, str) or not 1 <= len(token) <= 256:
            raise _invalid()
        _validate_target_fields(target_kind, target_id, expected_manifest_sha256, compatibility_digest, contract_digest)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        input_hash = acceptance_input_digest(
            actor,
            request_id=request_id,
            review_id=review_id,
            token_hash=token_hash,
            target_kind=target_kind,
            target_id=target_id,
            expected_manifest_sha256=expected_manifest_sha256,
            compatibility_digest=compatibility_digest,
            contract_digest=contract_digest,
        )
        with self._connect(write=True) as connection:
            # Read after the wait for the write lock: a review may expire meanwhile.
            now_dt = self._now_dt()
            now = _iso(now_dt)
            # Current initialized generation is validated BEFORE replay lookup so
            # an old-generation actor cannot replay an exact prior request body.
            self._require_initialized_generation_in(connection, actor.generation)
            existing = connection.execute(
                "SELECT * FROM recovery_request WHERE request_id = ?", (request_id,)
            ).fetchone()
            if existing is not None:
                if existing["input_hash"] == input_hash:
                    view = self._request_view(connection, existing)
                    return AcceptanceResult(request=view, replayed=True)
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REQUEST_CONFLICT,
                    "相同请求号的确认输入已变化，请使用新的请求号",
                    409,
                )
            review = connection.execute("SELECT * FROM recovery_review WHERE review_id = ?", (review_id,)).fetchone()
            if review is None:
                raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认不存在或已失效", 409)
            if review["expires_at"] <= now:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REVIEW_EXPIRED, "恢复确认已过期，请重新确认", 409
                )
            if not hmac.compare_digest(review["token_hash"], token_hash):
                raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认校验不匹配", 409)
            if (
                review["actor_user_id"] != actor.user_id
                or review["actor_username"] != actor.username
                or review["actor_auth_version"] != actor.auth_version
                or review["generation"] != actor.generation
            ):
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认与当前管理员不匹配", 409
                )
            if (
                review["target_kind"] != target_kind
                or review["target_id"] != target_id
                or review["expected_manifest_sha256"] != expected_manifest_sha256
                or review["compatibility_digest"] != compatibility_digest
                or review["contract_digest"] != contract_digest
            ):
                raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认目标不匹配", 409)

            def _source_unavailable() -> SystemRecoveryError:
                return errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认来源保护已失效", 409)

            if target_kind == "protection":
                # For protection the pin key is checked before eligibility so an
                # altered pin row keeps its REVIEW_MISMATCH code.
                self._require_review_source_pin_in(connection, review["pin_id"], target_kind, target_id)
                self._protection_admission_in(
                    connection, target_id, expected_manifest_sha256, unavailable=_source_unavailable
                )
            else:
                _full_set_admission_in(
                    connection,
                    target_id,
                    expected_manifest_sha256,
                    unavailable=_source_unavailable,
                )
                self._require_review_source_pin_in(connection, review["pin_id"], target_kind, target_id)
            retained = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
            if self._unfinished_pair_removal_in(connection):
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_RETAINED_LIMIT,
                    _RETAINED_REMOVAL_DETAIL,
                    507,
                )
            if retained > MAX_RETENTION_PAIRS:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_RETAINED_LIMIT,
                    _RETAINED_REMOVAL_DETAIL,
                    507,
                )
            if retained == MAX_RETENTION_PAIRS:
                expected_victim = self._replaced_pair_in(connection, target_kind=target_kind, target_id=target_id)
                if not hmac.compare_digest(contract_digest, recovery_contract_digest(expected_victim)):
                    raise errors.SystemRecoveryError(
                        errors.SYSTEM_RECOVERY_REVIEW_MISMATCH,
                        "应用、数据库结构或将被删除的保护已变化，请重新预览",
                        409,
                    )
            try:
                claim_owner_row(connection, kind="restore", run_id=request_id)
            except SystemBackupError as exc:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_BUSY, "已有备份或恢复操作占用执行位", 409
                ) from exc
            connection.execute(
                "INSERT INTO recovery_request(request_id,review_id,actor_user_id,actor_username,"
                "actor_auth_version,generation,target_kind,target_id,expected_manifest_sha256,"
                "compatibility_digest,contract_digest,target_admin_user_id,target_admin_username,"
                "proof_verified_at,input_hash,source_pin_id,phase,outcome,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    request_id,
                    review_id,
                    actor.user_id,
                    actor.username,
                    actor.auth_version,
                    actor.generation,
                    target_kind,
                    target_id,
                    expected_manifest_sha256,
                    compatibility_digest,
                    contract_digest,
                    review["target_admin_user_id"],
                    review["target_admin_username"],
                    review["proof_verified_at"],
                    input_hash,
                    review["pin_id"],
                    "accepted",
                    None,
                    now,
                    now,
                ),
            )
            updated_pin = connection.execute(
                "UPDATE pin SET purpose = 'recovery_request'"
                " WHERE pin_id = ? AND purpose = 'recovery_review' AND set_id = ?",
                (review["pin_id"], _source_pin_key(target_kind, target_id)),
            )
            if updated_pin.rowcount != 1:
                raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认来源保护已失效", 409)
            deleted = connection.execute("DELETE FROM recovery_review WHERE review_id = ?", (review_id,))
            if deleted.rowcount != 1:
                raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认已失效", 409)
            self._append_journal_in(connection, request_id, "accepted", now)
            row = self._request_row(connection, request_id)
            return AcceptanceResult(request=self._request_view(connection, row), replayed=False)

    # --- request views / transitions -------------------------------------

    def get_request(self, request_id: str) -> RecoveryRequestView:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            row = self._request_row(connection, request_id)
            return self._request_view(connection, row)

    def has_request(self, request_id: str) -> bool:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            return (
                connection.execute("SELECT 1 FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()
                is not None
            )

    def get_request_record(self, request_id: str) -> RecoveryRequestRecord:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            row = self._request_row(connection, request_id)
            return self._record_from_row(connection, row)

    def get_request_fence(self, request_id: str) -> RequestFenceEvidence | None:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            return self._request_fence_in(connection, request_id)

    def _request_fence_in(self, connection: sqlite3.Connection, request_id: str) -> RequestFenceEvidence | None:
        table_present = _request_fence_schema_state(connection)
        request_row = connection.execute(
            "SELECT * FROM recovery_request WHERE request_id = ?", (request_id,)
        ).fetchone()
        evidence_row = None
        if table_present:
            evidence_row = connection.execute(
                "SELECT * FROM recovery_request_fence WHERE request_id = ?", (request_id,)
            ).fetchone()
        if request_row is None:
            if evidence_row is not None:
                raise _store_invalid()
            raise _not_found()
        phase = request_row["phase"]
        if type(phase) is not str or phase not in REQUEST_PHASES:
            raise _history_unavailable()
        if not is_hex_id(request_row["generation"], 64):
            raise _store_invalid()
        install_row, generation_row = self._validated_install_generation_in(connection)
        entries = self._journal_entries_in(connection, request_id)
        codes = [code for code, _ in entries]
        pending_request_id = (
            generation_row["prepared_request_id"] if generation_row["prepared_generation"] is not None else None
        )
        if phase in _PRE_ONLY_PHASES:
            if evidence_row is not None:
                raise _store_invalid()
            if "fence_committed" in codes or "auth_fenced" in codes:
                raise _history_unavailable()
            if pending_request_id == request_id:
                raise _outcome_unknown()
            _validate_pre_fence_journal(codes, phase)
            return None
        if phase in _POST_ONLY_PHASES:
            if evidence_row is None:
                raise _history_unavailable()
            if pending_request_id == request_id:
                raise _store_invalid()
            evidence = _request_fence_from_row(evidence_row, request_id, install_row, request_row)
            active_counter = generation_row["active_counter"]
            if active_counter < evidence.post_counter:
                raise _store_invalid()
            if (
                active_counter == evidence.post_counter
                and generation_row["active_generation"] != evidence.post_generation
            ):
                raise _store_invalid()
            _validate_post_fence_journal(entries, phase, evidence.committed_at)
            return evidence
        raise _history_unavailable()

    def get_request_target_proof(self, request_id: str) -> TargetAdminProof:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            row = connection.execute(
                "SELECT target_admin_user_id, target_admin_username, proof_verified_at"
                " FROM recovery_request WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                raise _not_found()
            user_id = row["target_admin_user_id"]
            username = row["target_admin_username"]
            verified_at = row["proof_verified_at"]
            if type(user_id) is not int or user_id <= 0:
                raise _store_invalid()
            if type(username) is not str or not 1 <= len(username) <= 150 or "\x00" in username:
                raise _store_invalid()
            if not _valid_timestamp(verified_at):
                raise _store_invalid()
            return TargetAdminProof(
                target_user_id=user_id,
                target_username=username,
                verified_at=verified_at,
            )

    def _validated_install_generation_in(self, connection: sqlite3.Connection) -> tuple[sqlite3.Row, sqlite3.Row]:
        install_row = connection.execute("SELECT * FROM recovery_install WHERE id = 1").fetchone()
        generation_row = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
        if install_row is None or generation_row is None:
            raise _not_initialized()
        if install_row["state"] != "initialized":
            raise _store_invalid()
        if not is_hex_id(install_row["installation_id"], 32) or not is_hex_id(install_row["control_id"], 32):
            raise _store_invalid()
        active_counter = generation_row["active_counter"]
        if not is_hex_id(generation_row["active_generation"], 64):
            raise _store_invalid()
        if type(active_counter) is not int or active_counter < 0:
            raise _store_invalid()
        prepared_generation = generation_row["prepared_generation"]
        prepared_counter = generation_row["prepared_counter"]
        prepared_at = generation_row["prepared_at"]
        prepared_request_id = generation_row["prepared_request_id"]
        if prepared_generation is None:
            if prepared_counter is not None or prepared_at is not None or prepared_request_id is not None:
                raise _store_invalid()
            return install_row, generation_row
        if not is_hex_id(prepared_generation, 64):
            raise _store_invalid()
        if type(prepared_counter) is not int or prepared_counter != active_counter + 1:
            raise _store_invalid()
        if prepared_generation == generation_row["active_generation"]:
            raise _store_invalid()
        if not _valid_timestamp(prepared_at):
            raise _store_invalid()
        if prepared_request_id is not None and not is_hex_id(prepared_request_id, 32):
            raise _store_invalid()
        return install_row, generation_row

    def _journal_entries_in(self, connection: sqlite3.Connection, request_id: str) -> list[tuple[str, str]]:
        rows = connection.execute(
            "SELECT event_code, occurred_at FROM recovery_journal WHERE request_id = ? ORDER BY seq",
            (request_id,),
        ).fetchall()
        entries: list[tuple[str, str]] = []
        for row in rows:
            code = row["event_code"]
            occurred_at = row["occurred_at"]
            if type(code) is not str or code not in JOURNAL_EVENTS:
                raise _store_invalid()
            if not _valid_timestamp(occurred_at):
                raise _store_invalid()
            entries.append((code, occurred_at))
        return entries

    def list_requests(self, *, limit: int = MAX_PROJECTION_PAGE) -> RequestPage:
        _validate_limit(limit)
        with self._connect(write=False) as connection:
            total = connection.execute("SELECT COUNT(*) AS n FROM recovery_request").fetchone()["n"]
            rows = connection.execute(
                "SELECT * FROM recovery_request ORDER BY created_at DESC, request_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return RequestPage(
                items=tuple(self._request_view(connection, row) for row in rows),
                total=total,
                limit=limit,
            )

    def _release_request_source_pin_in(self, connection: sqlite3.Connection, request_id: str) -> None:
        row = connection.execute(
            "SELECT source_pin_id FROM recovery_request WHERE request_id = ?", (request_id,)
        ).fetchone()
        if row is None or row["source_pin_id"] is None:
            return
        pin_id = row["source_pin_id"]
        connection.execute(
            "DELETE FROM pin WHERE pin_id = ? AND purpose = 'recovery_request'"
            " AND NOT EXISTS (SELECT 1 FROM recovery_request r"
            " WHERE r.source_pin_id = pin.pin_id AND r.request_id != ?)",
            (pin_id, request_id),
        )

    def _require_restore_owner_in(self, connection: sqlite3.Connection, request_id: str) -> None:
        owner = connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone()
        if owner is None or owner["kind"] != "restore" or owner["run_id"] != request_id:
            raise _stale("恢复请求未持有执行位")

    def transition_request(self, request_id: str, *, to_phase: str) -> RecoveryRequestView:
        _validate_hex(request_id, 32)
        if to_phase not in REQUEST_PHASES:
            raise _invalid("未知的恢复阶段")
        if to_phase == "auth_fenced":
            raise _stale("认证栅栏只能由代际切换原子提交")
        now = self._now()
        with self._connect(write=True) as connection:
            return self._transition_request_in(connection, request_id, to_phase, now)

    def _transition_request_in(
        self,
        connection: sqlite3.Connection,
        request_id: str,
        to_phase: str,
        now: str,
    ) -> RecoveryRequestView:
        row = self._request_row(connection, request_id)
        current = row["phase"]
        if current in TERMINAL_PHASES:
            raise _stale("恢复请求已进入终态")
        if to_phase not in _PHASE_TRANSITIONS.get(current, set()):
            raise _stale("恢复阶段转换不合法")
        if (
            connection.execute(
                "SELECT 1 FROM recovery_attempt WHERE request_id = ? AND status = 'in_progress'",
                (request_id,),
            ).fetchone()
            is not None
        ):
            raise _stale("回滚尝试进行中，不能推进请求阶段")
        if to_phase == "aborted_before_switch":
            generation_row = connection.execute(
                "SELECT prepared_request_id FROM recovery_generation WHERE id = 1"
            ).fetchone()
            if generation_row is not None and generation_row["prepared_request_id"] == request_id:
                raise _stale("存在未解决的恢复代际准备记录，不能中止恢复请求")
        outcome = _TERMINAL_OUTCOME.get(to_phase)
        updated = connection.execute(
            "UPDATE recovery_request SET phase = ?, outcome = ?, updated_at = ? WHERE request_id = ? AND phase = ?",
            (to_phase, outcome, now, request_id, current),
        )
        if updated.rowcount != 1:
            raise _stale("恢复阶段已变化")
        if to_phase in OWNER_RELEASE_PHASES:
            connection.execute("DELETE FROM owner WHERE kind = 'restore' AND run_id = ?", (request_id,))
            self._release_request_source_pin_in(connection, request_id)
        if to_phase == "completed":
            self._move_to_removal_in(connection, request_id, row["target_kind"], row["target_id"], now)
        self._append_journal_in(connection, request_id, to_phase, now)
        return self._request_view(connection, self._request_row(connection, request_id))

    # --- request-owned full-set source authority -------------------------

    def _request_source_authority_in(
        self,
        connection: sqlite3.Connection,
        request_id: str,
        identities: tuple[tuple[int, int], tuple[int, int]],
    ) -> RequestSourceAuthority:
        request_row = self._request_row(connection, request_id)
        phase = request_row["phase"]
        if type(phase) is not str or phase not in REQUEST_PHASES:
            raise _store_invalid()
        if phase != "protection_verified":
            raise _stale("只有保护已验证的恢复请求可以暂存目标")
        request_row, install_row, generation_row, _present, _artifacts = self._protection_context_in(
            connection, request_id
        )
        target_kind = request_row["target_kind"]
        if type(target_kind) is not str or target_kind not in TARGET_KINDS:
            raise _store_invalid()
        target_id = request_row["target_id"]
        if not is_hex_id(target_id, 32):
            raise _store_invalid()
        expected_manifest = request_row["expected_manifest_sha256"]
        if not is_hex_id(expected_manifest, 64):
            raise _store_invalid()
        source_pin_id = request_row["source_pin_id"]
        if type(source_pin_id) is not int or source_pin_id <= 0:
            raise _store_invalid()
        if target_kind == "protection":
            # Protection checks its pin key before eligibility so an altered pin
            # row keeps STORAGE_INVALID; deterministic STALE/STORAGE from the
            # admission surface as such (never remapped to UNAVAILABLE).
            self._require_request_source_pin_in(connection, source_pin_id, target_kind, target_id)
            binding = self._protection_admission_in(
                connection,
                target_id,
                expected_manifest,
                unavailable=lambda: errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_UNSUPPORTED, "恢复前保护不可用", 422
                ),
            )
        else:
            _full_set_admission_in(
                connection,
                target_id,
                expected_manifest,
                unavailable=lambda: errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_UNSUPPORTED, "恢复来源备份集不可用", 422
                ),
            )
            self._require_request_source_pin_in(connection, source_pin_id, target_kind, target_id)
            binding = None
        holders = connection.execute(
            "SELECT request_id FROM recovery_request WHERE source_pin_id = ?", (source_pin_id,)
        ).fetchall()
        if len(holders) != 1 or holders[0]["request_id"] != request_id:
            raise _store_invalid()
        snapshot = GenerationSnapshot(
            installation_id=install_row["installation_id"],
            control_id=install_row["control_id"],
            counter=generation_row["active_counter"],
            generation=generation_row["active_generation"],
        )
        root_identity, file_identity = identities
        return RequestSourceAuthority(
            request_id=request_id,
            target_kind=target_kind,
            target_id=target_id,
            expected_manifest_sha256=expected_manifest,
            source_pin_id=source_pin_id,
            snapshot=snapshot,
            phase=phase,
            root_path=str(self._root),
            root_identity=root_identity,
            file_identity=file_identity,
            protection_binding=binding,
        )

    def _canonical_config_root(self) -> Path:
        return Path(os.path.abspath(self._config.system_backup_root))

    def _require_config_root_agreement(self) -> Path:
        current = self._canonical_config_root()
        if current != self._root or str(current) != str(self._root):
            raise _store_invalid()
        return current

    def _validate_authority_receipt(self, receipt: object) -> RequestSourceAuthority:
        if type(receipt) is not RequestSourceAuthority:
            raise _invalid()
        # Exactly the two literal source kinds; never consult (patched) TARGET_KINDS.
        if (
            type(receipt.request_id) is not str
            or type(receipt.target_kind) is not str
            or type(receipt.target_id) is not str
            or type(receipt.expected_manifest_sha256) is not str
            or not is_hex_id(receipt.request_id, 32)
            or receipt.target_kind not in {"full_set", "protection"}
            or not is_hex_id(receipt.target_id, 32)
            or not is_hex_id(receipt.expected_manifest_sha256, 64)
            or type(receipt.source_pin_id) is not int
            or receipt.source_pin_id <= 0
            or type(receipt.phase) is not str
            or receipt.phase not in REQUEST_PHASES
        ):
            raise _invalid()
        snapshot = receipt.snapshot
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
            raise _invalid()
        self._validate_protection_binding(receipt, snapshot)
        root_path = receipt.root_path
        if (
            type(root_path) is not str
            or not root_path
            or not os.path.isabs(root_path)
            or os.path.abspath(root_path) != root_path
        ):
            raise _invalid()
        for identity in (receipt.root_identity, receipt.file_identity):
            if (
                type(identity) is not tuple
                or len(identity) != 2
                or any(type(part) is not int or part < 0 for part in identity)
            ):
                raise _invalid()
        return receipt

    def _validate_protection_binding(self, receipt: RequestSourceAuthority, snapshot: GenerationSnapshot) -> None:
        """Exact binding class/fields before value ops; protection requires it, full_set forbids it."""
        binding = receipt.protection_binding
        if receipt.target_kind == "full_set":
            if binding is not None:
                raise _invalid()
            return
        if type(binding) is not ProtectionSourceBinding:
            raise _invalid()
        if (
            type(binding.producer_request_id) is not str
            or type(binding.pair_id) is not str
            or type(binding.pre_generation) is not str
            or type(binding.pre_counter) is not int
            or not is_hex_id(binding.producer_request_id, 32)
            or not is_hex_id(binding.pair_id, 32)
            or not is_hex_id(binding.pre_generation, 64)
            or not 0 <= binding.pre_counter < snapshot.counter
        ):
            raise _invalid()

    def _compare_authority(self, actual: RequestSourceAuthority, expected: RequestSourceAuthority) -> None:
        if actual != expected:
            physical_differs = (
                actual.root_path != expected.root_path
                or actual.root_identity != expected.root_identity
                or actual.file_identity != expected.file_identity
            )
            if physical_differs:
                raise _store_invalid()
            if not (actual.snapshot == expected.snapshot):
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
                    "系统恢复代际已变化，请重新确认后再操作",
                    409,
                )
            raise _stale()

    def read_request_source_authority(
        self,
        request_id: str,
        *,
        expected: RequestSourceAuthority | None = None,
    ) -> RequestSourceAuthority:
        _validate_hex(request_id, 32)
        if expected is not None:
            self._validate_authority_receipt(expected)
        self._require_config_root_agreement()
        if expected is not None:
            context = self._connect_identified(
                write=False,
                expected_root_identity=expected.root_identity,
                expected_file_identity=expected.file_identity,
            )
        else:
            context = self._connect_identified(write=False)
        with context as (connection, root_identity, file_identity):
            actual = self._request_source_authority_in(connection, request_id, (root_identity, file_identity))
        if expected is not None and actual != expected:
            self._compare_authority(actual, expected)
        return actual

    def publish_staged_verified(self, authority: RequestSourceAuthority) -> RecoveryRequestView:
        self._validate_authority_receipt(authority)
        self._require_config_root_agreement()
        if authority.root_path != str(self._root):
            raise _store_invalid()
        now = self._now()
        with self._connect_identified(
            write=True,
            expected_root_identity=authority.root_identity,
            expected_file_identity=authority.file_identity,
        ) as (connection, root_identity, file_identity):
            actual = self._request_source_authority_in(connection, authority.request_id, (root_identity, file_identity))
            self._compare_authority(actual, authority)
            return self._transition_request_in(connection, authority.request_id, "staged_verified", now)

    # --- activation plans -------------------------------------------------

    def _plan_from_row(self, row: sqlite3.Row) -> ActivationPlanRecord:
        return ActivationPlanRecord(
            request_id=row["request_id"],
            plan_kind=row["plan_kind"],
            plan_id=row["plan_id"],
            plan_sha256=row["plan_sha256"],
            byte_length=row["byte_length"],
            binding_digest=row["binding_digest"],
            descriptor_sha256=row["descriptor_sha256"],
            created_at=row["created_at"],
        )

    def record_activation_plan(self, request_id: str, descriptor: ActivationPlanDescriptor) -> ActivationPlanRecord:
        _validate_hex(request_id, 32)
        if not isinstance(descriptor, ActivationPlanDescriptor):
            raise _invalid()
        if descriptor.plan_kind not in PLAN_KINDS:
            raise _invalid()
        _validate_hex(descriptor.plan_id, 32)
        _validate_hex(descriptor.plan_sha256, 64)
        _validate_hex(descriptor.binding_digest, 64)
        if type(descriptor.byte_length) is not int or not 1 <= descriptor.byte_length <= MAX_PLAN_BYTES:
            raise _invalid("激活计划大小超出上限")
        digest = plan_descriptor_digest(descriptor)
        now = self._now()
        with self._connect(write=True) as connection:
            row = self._request_row(connection, request_id)
            if row["phase"] not in PRE_FENCE_PHASES:
                raise _stale("恢复代际已切换，激活计划不可再变更")
            existing = connection.execute(
                "SELECT * FROM recovery_plan WHERE request_id = ? AND plan_kind = ?",
                (request_id, descriptor.plan_kind),
            ).fetchone()
            if existing is not None:
                if (
                    existing["plan_id"] == descriptor.plan_id
                    and existing["plan_sha256"] == descriptor.plan_sha256
                    and existing["byte_length"] == descriptor.byte_length
                    and existing["binding_digest"] == descriptor.binding_digest
                    and existing["descriptor_sha256"] == digest
                ):
                    return self._plan_from_row(existing)
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REQUEST_CONFLICT, "激活计划已固定，不能修改", 409
                )
            if (
                connection.execute("SELECT 1 FROM recovery_plan WHERE plan_id = ?", (descriptor.plan_id,)).fetchone()
                is not None
            ):
                raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REQUEST_CONFLICT, "激活计划标识已被使用", 409)
            connection.execute(
                "INSERT INTO recovery_plan(request_id,plan_kind,plan_id,plan_sha256,byte_length,"
                "binding_digest,descriptor_sha256,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (
                    request_id,
                    descriptor.plan_kind,
                    descriptor.plan_id,
                    descriptor.plan_sha256,
                    descriptor.byte_length,
                    descriptor.binding_digest,
                    digest,
                    now,
                ),
            )
            self._append_journal_in(connection, request_id, "plan_recorded", now)
            row = connection.execute(
                "SELECT * FROM recovery_plan WHERE request_id = ? AND plan_kind = ?",
                (request_id, descriptor.plan_kind),
            ).fetchone()
            return self._plan_from_row(row)

    def activation_plans_ready(self, request_id: str) -> bool:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            self._request_exists(connection, request_id)
            return self._plans_ready_in(connection, request_id)

    def list_activation_plans(self, request_id: str) -> tuple[ActivationPlanRecord, ...]:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            self._request_exists(connection, request_id)
            rows = connection.execute(
                "SELECT * FROM recovery_plan WHERE request_id = ?"
                " ORDER BY CASE plan_kind WHEN 'target' THEN 0 ELSE 1 END",
                (request_id,),
            ).fetchall()
            return tuple(self._plan_from_row(row) for row in rows)

    # --- journal ----------------------------------------------------------

    def append_journal(self, request_id: str, event_code: str) -> None:
        _validate_hex(request_id, 32)
        if event_code not in JOURNAL_EVENTS:
            raise _invalid("未知的恢复日志事件")
        if event_code not in CALLER_JOURNAL_EVENTS:
            raise _invalid("仅允许追加信息性恢复日志事件")
        now = self._now()
        with self._connect(write=True) as connection:
            row = self._request_row(connection, request_id)
            if row["phase"] in TERMINAL_PHASES:
                raise _stale("恢复请求已进入终态")
            self._append_journal_in(connection, request_id, event_code, now)

    def list_journal(self, request_id: str, *, limit: int = MAX_PROJECTION_PAGE) -> JournalPage:
        _validate_hex(request_id, 32)
        _validate_limit(limit)
        with self._connect(write=False) as connection:
            self._request_exists(connection, request_id)
            total = connection.execute(
                "SELECT COUNT(*) AS n FROM recovery_journal WHERE request_id = ?", (request_id,)
            ).fetchone()["n"]
            rows = connection.execute(
                "SELECT * FROM recovery_journal WHERE request_id = ? ORDER BY seq LIMIT ?",
                (request_id, limit),
            ).fetchall()
            return JournalPage(
                items=tuple(
                    RecoveryJournalEntry(
                        request_id=row["request_id"],
                        seq=row["seq"],
                        event_code=row["event_code"],
                        occurred_at=row["occurred_at"],
                    )
                    for row in rows
                ),
                total=total,
                limit=limit,
            )

    # --- switch intents ---------------------------------------------------

    def _switch_from_row(self, row: sqlite3.Row) -> SwitchIntent:
        columns = set(row.keys())
        return SwitchIntent(
            request_id=row["request_id"],
            intent_seq=row["intent_seq"],
            resource_kind=row["resource_kind"],
            action=row["action"],
            expected_identity_sha256=row["expected_identity_sha256"],
            actual_identity_sha256=row["actual_identity_sha256"],
            result_code=row["result_code"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
            step_id=row["step_id"] if "step_id" in columns else None,
        )

    def _require_switch_phase_in(self, connection: sqlite3.Connection, request_id: str) -> None:
        row = self._request_row(connection, request_id)
        if row["phase"] not in SWITCH_INTENT_PHASES:
            raise _stale("当前恢复阶段不允许变更切换意图")

    def record_switch_intent(
        self,
        request_id: str,
        *,
        resource_kind: str,
        action: str,
        expected_identity_sha256: str,
        step_id: str | None = None,
    ) -> SwitchIntent:
        _validate_hex(request_id, 32)
        if resource_kind not in RESOURCE_KINDS or action not in SWITCH_ACTIONS:
            raise _invalid()
        _validate_hex(expected_identity_sha256, 64)
        if step_id is not None:
            _validate_hex(step_id, 32)
        now = self._now()
        with self._connect(write=True) as connection:
            self._require_switch_phase_in(connection, request_id)
            if step_id is not None:
                existing_rows = connection.execute(
                    "SELECT * FROM recovery_switch_intent WHERE request_id = ? AND step_id = ?",
                    (request_id, step_id),
                ).fetchall()
                if len(existing_rows) > 1:
                    raise _store_invalid("切换步骤身份重复")
                existing = existing_rows[0] if existing_rows else None
            else:
                existing_rows = connection.execute(
                    "SELECT * FROM recovery_switch_intent WHERE request_id = ? AND step_id IS NULL"
                    " AND resource_kind = ? AND action = ? AND expected_identity_sha256 = ? ORDER BY intent_seq",
                    (request_id, resource_kind, action, expected_identity_sha256),
                ).fetchall()
                if len(existing_rows) > 1:
                    raise errors.SystemRecoveryError(
                        errors.SYSTEM_RECOVERY_REQUEST_CONFLICT, "切换步骤身份不明确，必须固定步骤标识", 409
                    )
                existing = existing_rows[0] if existing_rows else None
            if existing is not None:
                if (
                    existing["resource_kind"] != resource_kind
                    or existing["action"] != action
                    or existing["expected_identity_sha256"] != expected_identity_sha256
                ):
                    raise errors.SystemRecoveryError(
                        errors.SYSTEM_RECOVERY_REQUEST_CONFLICT, "切换步骤身份与已记录内容不一致", 409
                    )
                return self._switch_from_row(existing)
            count = connection.execute(
                "SELECT COUNT(*) AS n FROM recovery_switch_intent WHERE request_id = ?", (request_id,)
            ).fetchone()["n"]
            if count >= MAX_SWITCH_INTENTS_PER_REQUEST:
                raise _stale("切换步骤数量超出上限")
            seq = connection.execute(
                "SELECT COALESCE(MAX(intent_seq), 0) + 1 AS next FROM recovery_switch_intent WHERE request_id = ?",
                (request_id,),
            ).fetchone()["next"]
            connection.execute(
                "INSERT INTO recovery_switch_intent(request_id,intent_seq,resource_kind,action,"
                "expected_identity_sha256,actual_identity_sha256,result_code,created_at,completed_at,step_id)"
                " VALUES(?,?,?,?,?,NULL,'intent',?,NULL,?)",
                (request_id, seq, resource_kind, action, expected_identity_sha256, now, step_id),
            )
            self._append_journal_in(connection, request_id, "switch_intent_recorded", now)
            row = connection.execute(
                "SELECT * FROM recovery_switch_intent WHERE request_id = ? AND intent_seq = ?",
                (request_id, seq),
            ).fetchone()
            return self._switch_from_row(row)

    def complete_switch_intent(
        self,
        request_id: str,
        intent_seq: int,
        *,
        actual_identity_sha256: str,
        verified: bool,
    ) -> SwitchIntent:
        _validate_hex(request_id, 32)
        if type(intent_seq) is not int or intent_seq <= 0:
            raise _invalid()
        _validate_hex(actual_identity_sha256, 64)
        if type(verified) is not bool:
            raise _invalid()
        now = self._now()
        with self._connect(write=True) as connection:
            self._require_switch_phase_in(connection, request_id)
            row = connection.execute(
                "SELECT * FROM recovery_switch_intent WHERE request_id = ? AND intent_seq = ?",
                (request_id, intent_seq),
            ).fetchone()
            if row is None:
                raise _not_found()
            if not verified:
                result_code = "failed"
            elif actual_identity_sha256 == row["expected_identity_sha256"]:
                result_code = "verified"
            else:
                result_code = "mismatch"
            if row["result_code"] != "intent":
                if row["result_code"] == result_code and row["actual_identity_sha256"] == actual_identity_sha256:
                    return self._switch_from_row(row)
                raise _stale("切换意图已记录结果")
            connection.execute(
                "UPDATE recovery_switch_intent SET actual_identity_sha256 = ?, result_code = ?,"
                " completed_at = ? WHERE request_id = ? AND intent_seq = ? AND result_code = 'intent'",
                (actual_identity_sha256, result_code, now, request_id, intent_seq),
            )
            self._append_journal_in(connection, request_id, "switch_intent_completed", now)
            updated = connection.execute(
                "SELECT * FROM recovery_switch_intent WHERE request_id = ? AND intent_seq = ?",
                (request_id, intent_seq),
            ).fetchone()
            return self._switch_from_row(updated)

    def list_switch_intents(self, request_id: str) -> tuple[SwitchIntent, ...]:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            rows = connection.execute(
                "SELECT * FROM recovery_switch_intent WHERE request_id = ? ORDER BY intent_seq",
                (request_id,),
            ).fetchall()
            return tuple(self._switch_from_row(row) for row in rows)

    # --- rollback attempts ------------------------------------------------

    def _attempt_from_row(self, row: sqlite3.Row) -> RollbackAttempt:
        return RollbackAttempt(
            request_id=row["request_id"],
            attempt_no=row["attempt_no"],
            process_instance_id=row["process_instance_id"],
            status=row["status"],
            detail_code=row["detail_code"],
            started_at=row["started_at"],
            deadline_at=row["deadline_at"],
            finished_at=row["finished_at"],
        )

    def _select_rollback_attempt_in(
        self, connection: sqlite3.Connection, request_id: str, attempt_no: int
    ) -> sqlite3.Row:
        attempt = connection.execute(
            "SELECT * FROM recovery_attempt WHERE request_id = ? AND attempt_no = ?",
            (request_id, attempt_no),
        ).fetchone()
        if attempt is None:
            raise _not_found()
        if attempt["status"] != "in_progress":
            raise _stale("回滚尝试已结束")
        latest = connection.execute(
            "SELECT MAX(attempt_no) AS n FROM recovery_attempt WHERE request_id = ?", (request_id,)
        ).fetchone()["n"]
        if attempt_no != latest:
            raise _stale("只能更新最新的回滚尝试")
        return attempt

    def _current_boot_id(self, process_instance_id: str | None) -> str:
        current = current_process_instance_id()
        if process_instance_id is not None:
            _validate_hex(process_instance_id, 32)
            if process_instance_id != current:
                raise _stale("回滚尝试必须由当前进程完成")
        return current

    def begin_rollback_attempt(self, request_id: str, *, process_instance_id: str | None = None) -> RollbackAttempt:
        _validate_hex(request_id, 32)
        if process_instance_id is None:
            process_instance_id = current_process_instance_id()
        else:
            _validate_hex(process_instance_id, 32)
        now_dt = self._now_dt()
        now = _iso(now_dt)
        deadline = _iso(now_dt + timedelta(seconds=ROLLBACK_ATTEMPT_SECONDS))
        exhausted_error = False
        created: sqlite3.Row | None = None
        with self._connect(write=True) as connection:
            row = self._request_row(connection, request_id)
            if row["phase"] in TERMINAL_PHASES and row["phase"] != "blocked":
                raise _stale("恢复请求已进入终态")
            if row["phase"] != "blocked" and row["phase"] not in ROLLBACK_ALLOWED_PHASES:
                raise _stale("当前阶段不能开始回滚")
            self._require_restore_owner_in(connection, request_id)
            if (
                connection.execute(
                    "SELECT 1 FROM recovery_attempt WHERE process_instance_id = ?",
                    (process_instance_id,),
                ).fetchone()
                is not None
            ):
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_RESTART_REQUIRED,
                    "当前进程已尝试过回滚，必须重启后再继续",
                    409,
                )
            attempts = connection.execute(
                "SELECT * FROM recovery_attempt WHERE request_id = ? ORDER BY attempt_no",
                (request_id,),
            ).fetchall()
            for old in attempts:
                if old["status"] == "in_progress":
                    connection.execute(
                        "UPDATE recovery_attempt SET status = 'failed', detail_code = 'interrupted',"
                        " finished_at = ? WHERE request_id = ? AND attempt_no = ?",
                        (now, request_id, old["attempt_no"]),
                    )
                    self._append_journal_in(connection, request_id, "rollback_attempt_failed", now)
            if len(attempts) >= MAX_ROLLBACK_ATTEMPTS:
                if row["phase"] != "blocked":
                    connection.execute(
                        "UPDATE recovery_request SET phase = 'blocked', outcome = 'blocked', updated_at = ?"
                        " WHERE request_id = ?",
                        (now, request_id),
                    )
                    self._append_journal_in(connection, request_id, "blocked", now)
                exhausted_error = True
            else:
                if row["phase"] == "blocked":
                    raise _stale("当前阶段不能开始回滚")
                attempt_no = len(attempts) + 1
                connection.execute(
                    "INSERT INTO recovery_attempt(request_id,attempt_no,process_instance_id,status,"
                    "detail_code,started_at,deadline_at,finished_at) VALUES(?,?,?,?,NULL,?,?,NULL)",
                    (request_id, attempt_no, process_instance_id, "in_progress", now, deadline),
                )
                connection.execute(
                    "UPDATE recovery_request SET phase = 'rolling_back', outcome = 'rollback_pending_restart',"
                    " updated_at = ? WHERE request_id = ?",
                    (now, request_id),
                )
                if row["phase"] != "rolling_back":
                    self._append_journal_in(connection, request_id, "rolling_back", now)
                self._append_journal_in(connection, request_id, "rollback_attempt_started", now)
                created = connection.execute(
                    "SELECT * FROM recovery_attempt WHERE request_id = ? AND attempt_no = ?",
                    (request_id, attempt_no),
                ).fetchone()
        if exhausted_error:
            raise errors.SystemRecoveryError(
                errors.SYSTEM_RECOVERY_ATTEMPT_EXHAUSTED,
                "跨重启回滚尝试次数已达上限，需要人工处理",
                409,
            )
        if created is None:
            raise _store_invalid()
        return self._attempt_from_row(created)

    def fail_rollback_attempt(
        self,
        request_id: str,
        attempt_no: int,
        *,
        detail_code: str,
        process_instance_id: str | None = None,
    ) -> RollbackAttempt:
        _validate_hex(request_id, 32)
        if type(attempt_no) is not int or attempt_no <= 0:
            raise _invalid()
        if detail_code not in ROLLBACK_DETAIL_CODES:
            raise _invalid("回滚失败原因不合法")
        boot_id = self._current_boot_id(process_instance_id)
        now = self._now()
        with self._connect(write=True) as connection:
            row = self._request_row(connection, request_id)
            if row["phase"] != "rolling_back":
                raise _stale("当前阶段不能更新回滚尝试")
            attempt = self._select_rollback_attempt_in(connection, request_id, attempt_no)
            if attempt["process_instance_id"] != boot_id:
                raise _stale("回滚尝试不属于当前进程")
            if now > attempt["deadline_at"]:
                raise _stale("回滚尝试已超过期限")
            connection.execute(
                "UPDATE recovery_attempt SET status = 'failed', detail_code = ?, finished_at = ?"
                " WHERE request_id = ? AND attempt_no = ? AND status = 'in_progress'",
                (detail_code, now, request_id, attempt_no),
            )
            failed = connection.execute(
                "SELECT COUNT(*) AS n FROM recovery_attempt WHERE request_id = ? AND status = 'failed'",
                (request_id,),
            ).fetchone()["n"]
            if failed >= MAX_ROLLBACK_ATTEMPTS:
                phase, outcome = "blocked", "blocked"
            else:
                phase, outcome = "rolling_back", "rollback_pending_restart"
            connection.execute(
                "UPDATE recovery_request SET phase = ?, outcome = ?, updated_at = ? WHERE request_id = ?",
                (phase, outcome, now, request_id),
            )
            self._append_journal_in(connection, request_id, "rollback_attempt_failed", now)
            if phase == "blocked":
                self._append_journal_in(connection, request_id, "blocked", now)
            updated = connection.execute(
                "SELECT * FROM recovery_attempt WHERE request_id = ? AND attempt_no = ?",
                (request_id, attempt_no),
            ).fetchone()
            return self._attempt_from_row(updated)

    def complete_rollback_attempt(
        self, request_id: str, attempt_no: int, *, process_instance_id: str | None = None
    ) -> RollbackAttempt:
        _validate_hex(request_id, 32)
        if type(attempt_no) is not int or attempt_no <= 0:
            raise _invalid()
        boot_id = self._current_boot_id(process_instance_id)
        now = self._now()
        with self._connect(write=True) as connection:
            row = self._request_row(connection, request_id)
            if row["phase"] != "rolling_back":
                raise _stale("当前阶段不能完成回滚尝试")
            attempt = self._select_rollback_attempt_in(connection, request_id, attempt_no)
            if attempt["process_instance_id"] != boot_id:
                raise _stale("回滚尝试不属于当前进程")
            if now > attempt["deadline_at"]:
                raise _stale("回滚尝试已超过期限")
            updated_attempt = connection.execute(
                "UPDATE recovery_attempt SET status = 'verified', detail_code = NULL, finished_at = ?"
                " WHERE request_id = ? AND attempt_no = ? AND status = 'in_progress'",
                (now, request_id, attempt_no),
            )
            if updated_attempt.rowcount != 1:
                raise _stale("回滚尝试已结束")
            updated_request = connection.execute(
                "UPDATE recovery_request SET phase = 'rolled_back', outcome = 'rolled_back',"
                " updated_at = ? WHERE request_id = ? AND phase = 'rolling_back'",
                (now, request_id),
            )
            if updated_request.rowcount != 1:
                raise _stale("恢复请求状态已变化")
            connection.execute("DELETE FROM owner WHERE kind = 'restore' AND run_id = ?", (request_id,))
            self._release_request_source_pin_in(connection, request_id)
            self._move_to_removal_in(connection, request_id, row["target_kind"], row["target_id"], now)
            self._append_journal_in(connection, request_id, "rollback_attempt_verified", now)
            self._append_journal_in(connection, request_id, "rolled_back", now)
            updated = connection.execute(
                "SELECT * FROM recovery_attempt WHERE request_id = ? AND attempt_no = ?",
                (request_id, attempt_no),
            ).fetchone()
            return self._attempt_from_row(updated)

    def list_attempts(self, request_id: str) -> tuple[RollbackAttempt, ...]:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            rows = connection.execute(
                "SELECT * FROM recovery_attempt WHERE request_id = ? ORDER BY attempt_no",
                (request_id,),
            ).fetchall()
            return tuple(self._attempt_from_row(row) for row in rows)

    # --- retained generation pairs ---------------------------------------

    def _pair_from_row(self, row: sqlite3.Row) -> RetainedPair:
        return RetainedPair(
            pair_id=row["pair_id"],
            request_id=row["request_id"],
            state=row["state"],
            protection_id=row["protection_id"],
            old_generation_id=row["old_generation_id"],
            created_at=row["created_at"],
            activated_at=row["activated_at"],
        )

    def count_retained_pairs(self) -> int:
        with self._connect(write=False) as connection:
            return connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]

    def _require_retained_pair_capacity_in(self, connection: sqlite3.Connection) -> None:
        count = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
        if count > MAX_RETENTION_PAIRS:
            raise errors.SystemRecoveryError(
                errors.SYSTEM_RECOVERY_RETAINED_LIMIT,
                "保留的恢复代际数量已达上限，不会自动清理",
                507,
            )

    def _unfinished_pair_removal_in(self, connection: sqlite3.Connection) -> bool:
        if not _pair_removal_schema_state(connection):
            return False
        return (
            connection.execute("SELECT 1 FROM recovery_pair_removal WHERE removed_at IS NULL LIMIT 1").fetchone()
            is not None
        )

    def _pair_removal_rows_in(
        self, connection: sqlite3.Connection, *, unfinished_only: bool = False
    ) -> tuple[PairRemoval, ...]:
        if not _pair_removal_schema_state(connection):
            return ()
        sql = "SELECT * FROM recovery_pair_removal"
        if unfinished_only:
            sql += " WHERE removed_at IS NULL"
        sql += " ORDER BY created_at, pair_id"
        removals: list[PairRemoval] = []
        for row in connection.execute(sql).fetchall():
            removal = _pair_removal_from_row(row)
            if (
                connection.execute(
                    "SELECT 1 FROM recovery_request WHERE request_id = ?", (removal.request_id,)
                ).fetchone()
                is None
            ):
                raise _store_invalid()
            removals.append(removal)
        return tuple(removals)

    def _replaced_pair_row_in(
        self,
        connection: sqlite3.Connection,
        *,
        target_kind: str,
        target_id: str,
        exclude_request_id: str | None = None,
    ) -> sqlite3.Row | None:
        rows = connection.execute(
            "SELECT p.* FROM recovery_retained_pair p"
            " LEFT JOIN recovery_request r ON r.request_id = p.request_id"
            " ORDER BY CASE WHEN r.phase = 'aborted_before_switch' THEN 0 ELSE 1 END, p.created_at, p.rowid"
        ).fetchall()
        excluded_pair_ids: set[str] = set()
        if target_kind == "protection" and _protection_artifact_schema_state(connection):
            for row in connection.execute(
                "SELECT pair_id FROM recovery_protection_artifact WHERE protection_id = ?",
                (target_id,),
            ).fetchall():
                excluded_pair_ids.add(row["pair_id"])
        for row in rows:
            if exclude_request_id is not None and row["request_id"] == exclude_request_id:
                continue
            if target_kind == "protection" and (
                row["protection_id"] == target_id or row["pair_id"] in excluded_pair_ids
            ):
                continue
            return row
        return None

    def _replaced_pair_in(
        self,
        connection: sqlite3.Connection,
        *,
        target_kind: str,
        target_id: str,
        exclude_request_id: str | None = None,
    ) -> str | None:
        row = self._replaced_pair_row_in(
            connection,
            target_kind=target_kind,
            target_id=target_id,
            exclude_request_id=exclude_request_id,
        )
        return None if row is None else row["pair_id"]

    def replaced_pair_record(self, target_kind: str, target_id: str) -> RetainedPair | None:
        if type(target_kind) is not str or target_kind not in TARGET_KINDS:
            raise _invalid()
        _validate_hex(target_id, 32)
        with self._connect(write=False) as connection:
            if self._unfinished_pair_removal_in(connection):
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_RETAINED_LIMIT,
                    _RETAINED_REMOVAL_DETAIL,
                    507,
                )
            retained = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
            if retained > MAX_RETENTION_PAIRS:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_RETAINED_LIMIT,
                    _RETAINED_REMOVAL_DETAIL,
                    507,
                )
            if retained < MAX_RETENTION_PAIRS:
                return None
            row = self._replaced_pair_row_in(connection, target_kind=target_kind, target_id=target_id)
            return None if row is None else self._pair_from_row(row)

    def replaced_pair(self, target_kind: str, target_id: str) -> str | None:
        record = self.replaced_pair_record(target_kind, target_id)
        return None if record is None else record.pair_id

    def _move_pair_row_in(
        self, connection: sqlite3.Connection, pair_row: sqlite3.Row, requested_at: str
    ) -> PairRemoval:
        if not _retained_pair_binding_valid(pair_row):
            raise _store_invalid()
        pair_id = pair_row["pair_id"]
        request_id = pair_row["request_id"]
        protection_id = pair_row["protection_id"]
        artifact_row = None
        if _protection_artifact_schema_state(connection):
            artifact_row = connection.execute(
                "SELECT * FROM recovery_protection_artifact WHERE pair_id = ?", (pair_id,)
            ).fetchone()
            if artifact_row is not None:
                if artifact_row["request_id"] != request_id:
                    raise _store_invalid()
                artifact_protection_id = artifact_row["protection_id"]
                if not is_hex_id(artifact_protection_id, 32):
                    raise _store_invalid()
                if pair_row["state"] == "active" and protection_id != artifact_protection_id:
                    raise _store_invalid()
                protection_id = artifact_protection_id
        if pair_row["state"] == "active" and not is_hex_id(protection_id, 32):
            raise _store_invalid()
        if protection_id is not None and not is_hex_id(protection_id, 32):
            raise _store_invalid()
        if not _pair_removal_schema_state(connection):
            connection.execute(_PAIR_REMOVAL_SQL)
        connection.execute(
            "INSERT INTO recovery_pair_removal(pair_id,request_id,protection_id,created_at,"
            "requested_at,removed_at) VALUES(?,?,?,?,?,NULL)",
            (pair_id, request_id, protection_id, pair_row["created_at"], requested_at),
        )
        if artifact_row is not None:
            connection.execute("DELETE FROM recovery_protection_artifact WHERE pair_id = ?", (pair_id,))
        deleted_pair = connection.execute("DELETE FROM recovery_retained_pair WHERE pair_id = ?", (pair_id,))
        if deleted_pair.rowcount != 1:
            raise sqlite3.IntegrityError("retained pair row changed during removal")
        return PairRemoval(
            pair_id=pair_id,
            request_id=request_id,
            protection_id=protection_id,
            created_at=pair_row["created_at"],
            requested_at=requested_at,
            removed_at=None,
        )

    def _move_to_removal_in(
        self,
        connection: sqlite3.Connection,
        request_id: str,
        target_kind: str,
        target_id: str,
        now: str,
    ) -> PairRemoval | None:
        connection.execute("SAVEPOINT recovery_pair_removal")
        try:
            retained = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
            result: PairRemoval | None = None
            if retained > MAX_RETENTION_PAIRS:
                request_row = connection.execute(
                    "SELECT contract_digest FROM recovery_request WHERE request_id = ?", (request_id,)
                ).fetchone()
                victim_id = self._replaced_pair_in(
                    connection,
                    target_kind=target_kind,
                    target_id=target_id,
                    exclude_request_id=request_id,
                )
                if victim_id is not None:
                    stored = request_row["contract_digest"] if request_row is not None else None
                    if not isinstance(stored, str) or not hmac.compare_digest(
                        stored, recovery_contract_digest(victim_id)
                    ):
                        logger.warning("system recovery pair removal skipped: contract_mismatch")
                        connection.execute("RELEASE SAVEPOINT recovery_pair_removal")
                        return None
                    pair_row = connection.execute(
                        "SELECT * FROM recovery_retained_pair WHERE pair_id = ?", (victim_id,)
                    ).fetchone()
                    if pair_row is not None and _retained_pair_binding_valid(pair_row):
                        result = self._move_pair_row_in(connection, pair_row, now)
        except (SystemRecoveryError, sqlite3.Error) as exc:
            connection.execute("ROLLBACK TO SAVEPOINT recovery_pair_removal")
            connection.execute("RELEASE SAVEPOINT recovery_pair_removal")
            code = exc.code if isinstance(exc, SystemRecoveryError) else "sqlite_error"
            logger.warning("system recovery pair removal skipped: %s", code)
            return None
        connection.execute("RELEASE SAVEPOINT recovery_pair_removal")
        return result

    def begin_pair_removals(self) -> tuple[PairRemoval, ...]:
        now = self._now()
        with self._connect(write=True) as connection:
            rows = connection.execute(
                "SELECT p.* FROM recovery_retained_pair p"
                " JOIN recovery_request r ON r.request_id = p.request_id"
                " WHERE r.phase = 'aborted_before_switch' ORDER BY p.created_at, p.rowid"
            ).fetchall()
            for pair_row in rows:
                self._move_pair_row_in(connection, pair_row, now)
            retained = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
            if retained > MAX_RETENTION_PAIRS and not self._unfinished_requests_or_owner_in(connection):
                newest = connection.execute(
                    "SELECT r.request_id, r.target_kind, r.target_id FROM recovery_request r"
                    " JOIN recovery_retained_pair p ON p.request_id = r.request_id"
                    " WHERE r.phase IN ('completed', 'rolled_back')"
                    " ORDER BY r.rowid DESC LIMIT 1"
                ).fetchone()
                if newest is not None:
                    self._move_to_removal_in(
                        connection, newest["request_id"], newest["target_kind"], newest["target_id"], now
                    )
            return self._pair_removal_rows_in(connection, unfinished_only=True)

    def _unfinished_requests_or_owner_in(self, connection: sqlite3.Connection) -> bool:
        if connection.execute("SELECT 1 FROM owner WHERE kind = 'restore' LIMIT 1").fetchone() is not None:
            return True
        placeholders = ", ".join("?" for _ in TERMINAL_PHASES)
        return (
            connection.execute(
                f"SELECT 1 FROM recovery_request WHERE phase NOT IN ({placeholders}) LIMIT 1",
                tuple(sorted(TERMINAL_PHASES)),
            ).fetchone()
            is not None
        )

    def list_pair_removals(self) -> tuple[PairRemoval, ...]:
        with self._connect(write=False) as connection:
            return self._pair_removal_rows_in(connection)

    def finish_pair_removal(self, pair_id: str, *, removed_at: str | None = None) -> PairRemoval:
        _validate_hex(pair_id, 32)
        if removed_at is not None and not _valid_timestamp(removed_at):
            raise _invalid()
        now = self._now() if removed_at is None else removed_at
        with self._connect(write=True) as connection:
            if not _pair_removal_schema_state(connection):
                raise _not_found()
            row = connection.execute("SELECT * FROM recovery_pair_removal WHERE pair_id = ?", (pair_id,)).fetchone()
            if row is None:
                raise _not_found()
            if row["removed_at"] is None:
                connection.execute(
                    "UPDATE recovery_pair_removal SET removed_at = ? WHERE pair_id = ? AND removed_at IS NULL",
                    (now, pair_id),
                )
                row = connection.execute("SELECT * FROM recovery_pair_removal WHERE pair_id = ?", (pair_id,)).fetchone()
            return _pair_removal_from_row(row)

    def removed_request_ids(self) -> frozenset[str]:
        return frozenset(removal.request_id for removal in self.list_pair_removals() if removal.removed_at is not None)

    def has_active_restore_owner(self) -> bool:
        with self._connect(write=False) as connection:
            return connection.execute("SELECT 1 FROM owner WHERE kind = 'restore' LIMIT 1").fetchone() is not None

    def _insert_incomplete_retained_pair_in(
        self, connection: sqlite3.Connection, request_id: str, now: str
    ) -> RetainedPair:
        self._require_retained_pair_capacity_in(connection)
        pair_id = secrets.token_hex(16)
        connection.execute(
            "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
            "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,?,NULL)",
            (pair_id, request_id, now),
        )
        row = connection.execute("SELECT * FROM recovery_retained_pair WHERE pair_id = ?", (pair_id,)).fetchone()
        return self._pair_from_row(row)

    def record_retained_pair(self, request_id: str) -> RetainedPair:
        _validate_hex(request_id, 32)
        now = self._now()
        with self._connect(write=True) as connection:
            self._request_exists(connection, request_id)
            existing_rows = connection.execute(
                "SELECT * FROM recovery_retained_pair WHERE request_id = ? ORDER BY pair_id", (request_id,)
            ).fetchall()
            if len(existing_rows) > 1:
                raise _store_invalid("保留恢复代际记录不一致")
            if existing_rows:
                # Exact retry after a lost response returns the already-recorded
                # pair rather than allocating a second one.
                return self._pair_from_row(existing_rows[0])
            return self._insert_incomplete_retained_pair_in(connection, request_id, now)

    def activate_retained_pair(self, pair_id: str, *, protection_id: str, old_generation_id: str) -> RetainedPair:
        _validate_hex(pair_id, 32)
        _validate_hex(protection_id, 32)
        _validate_hex(old_generation_id, 32)
        now = self._now()
        with self._connect(write=True) as connection:
            row = connection.execute("SELECT * FROM recovery_retained_pair WHERE pair_id = ?", (pair_id,)).fetchone()
            if row is None:
                raise _not_found()
            if row["state"] == "active":
                if row["protection_id"] == protection_id and row["old_generation_id"] == old_generation_id:
                    return self._pair_from_row(row)
                raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REQUEST_CONFLICT, "保留恢复代际身份不一致", 409)
            connection.execute(
                "UPDATE recovery_retained_pair SET state = 'active', protection_id = ?,"
                " old_generation_id = ?, activated_at = ? WHERE pair_id = ?",
                (protection_id, old_generation_id, now, pair_id),
            )
            updated = connection.execute(
                "SELECT * FROM recovery_retained_pair WHERE pair_id = ?", (pair_id,)
            ).fetchone()
            return self._pair_from_row(updated)

    def list_retained_pairs(self, *, limit: int = MAX_PROJECTION_PAGE) -> RetainedPairPage:
        _validate_limit(limit)
        with self._connect(write=False) as connection:
            total = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
            rows = connection.execute(
                "SELECT * FROM recovery_retained_pair ORDER BY created_at, pair_id LIMIT ?",
                (limit,),
            ).fetchall()
            return RetainedPairPage(
                items=tuple(self._pair_from_row(row) for row in rows),
                total=total,
                limit=limit,
            )

    # --- protection artifact registry -------------------------------------

    def _decode_protection_artifact_in(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row,
        install_row: sqlite3.Row,
    ) -> ProtectionArtifact:
        request_row = connection.execute(
            "SELECT * FROM recovery_request WHERE request_id = ?", (row["request_id"],)
        ).fetchone()
        pair_row = connection.execute(
            "SELECT * FROM recovery_retained_pair WHERE pair_id = ?", (row["pair_id"],)
        ).fetchone()
        if request_row is None or pair_row is None:
            raise _store_invalid()
        return _protection_artifact_from_rows(row, request_row, install_row, pair_row)

    def _protection_registry_in(
        self,
        connection: sqlite3.Connection,
        install_row: sqlite3.Row,
    ) -> tuple[bool, tuple[ProtectionArtifact, ...]]:
        present = _protection_artifact_schema_state(connection)
        if not present:
            return False, ()
        artifact_count = connection.execute("SELECT COUNT(*) AS n FROM recovery_protection_artifact").fetchone()["n"]
        pair_count = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
        if artifact_count > MAX_STORED_PAIRS or pair_count > MAX_STORED_PAIRS:
            raise _store_invalid()
        rows = connection.execute(
            "SELECT * FROM recovery_protection_artifact ORDER BY created_at, protection_id LIMIT ?",
            (MAX_STORED_PAIRS,),
        ).fetchall()
        if len(rows) != artifact_count:
            raise _store_invalid()
        artifacts = tuple(self._decode_protection_artifact_in(connection, row, install_row) for row in rows)
        return True, artifacts

    def _require_review_source_pin_in(
        self,
        connection: sqlite3.Connection,
        pin_id: int,
        target_kind: str,
        target_id: str,
    ) -> None:
        pin = connection.execute("SELECT * FROM pin WHERE pin_id = ?", (pin_id,)).fetchone()
        if (
            pin is None
            or pin["purpose"] != "recovery_review"
            or pin["set_id"] != _source_pin_key(target_kind, target_id)
        ):
            raise errors.SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "恢复确认来源保护已失效", 409)

    def _require_request_source_pin_in(
        self,
        connection: sqlite3.Connection,
        pin_id: int,
        target_kind: str,
        target_id: str,
    ) -> None:
        pin = connection.execute("SELECT * FROM pin WHERE pin_id = ?", (pin_id,)).fetchone()
        if (
            pin is None
            or pin["purpose"] != "recovery_request"
            or pin["set_id"] != _source_pin_key(target_kind, target_id)
        ):
            raise _store_invalid()

    def _source_admission_in(
        self,
        connection: sqlite3.Connection,
        target_kind: str,
        target_id: str,
        expected_manifest_sha256: str,
        *,
        unavailable: Callable[[], SystemRecoveryError],
    ) -> ProtectionSourceBinding | None:
        """Admit a restore source by kind: full_set keeps its existing rule, protection is new."""
        if target_kind == "protection":
            return self._protection_admission_in(
                connection, target_id, expected_manifest_sha256, unavailable=unavailable
            )
        _full_set_admission_in(connection, target_id, expected_manifest_sha256, unavailable=unavailable)
        return None

    def _protection_admission_in(
        self,
        connection: sqlite3.Connection,
        target_id: str,
        expected_manifest_sha256: str,
        *,
        unavailable: Callable[[], SystemRecoveryError],
    ) -> ProtectionSourceBinding:
        """Check one retained protection as a later restore source.

        Checked in this order: generation anchors, pending fence, registry row,
        verified state and hash, active pair, producing request phase and
        outcome, fence evidence, pre-counter and the pair's ``old_generation_id``.
        The decoders already bind pre-generation and pair identity. Raises
        ``unavailable()`` for a merely ineligible source and closed control errors
        for contradictions.
        """
        install_row, generation_row = self._validated_install_generation_in(connection)
        if generation_row["prepared_generation"] is not None:
            raise _stale("存在未解决的恢复代际准备记录")
        present, artifacts = self._protection_registry_in(connection, install_row)
        artifact = None
        if present:
            artifact = next((item for item in artifacts if item.protection_id == target_id), None)
        if artifact is None or artifact.state != "verified":
            raise unavailable()
        if artifact.manifest_sha256 != expected_manifest_sha256:
            raise unavailable()
        pair = connection.execute(
            "SELECT * FROM recovery_retained_pair WHERE pair_id = ?", (artifact.pair_id,)
        ).fetchone()
        if pair is None or pair["state"] != "active":
            raise unavailable()
        producer = connection.execute(
            "SELECT phase, outcome FROM recovery_request WHERE request_id = ?", (artifact.request_id,)
        ).fetchone()
        if producer is None or producer["phase"] not in {"completed", "rolled_back"}:
            raise unavailable()
        if producer["outcome"] != producer["phase"]:
            raise _store_invalid()
        evidence = self._request_fence_in(connection, artifact.request_id)
        if evidence is None:
            raise _store_invalid()
        if evidence.pre_counter != artifact.pre_counter:
            raise _store_invalid()
        if pair["old_generation_id"] != evidence.pre_generation[:32]:
            raise _store_invalid()
        return ProtectionSourceBinding(
            producer_request_id=artifact.request_id,
            pair_id=artifact.pair_id,
            pre_counter=evidence.pre_counter,
            pre_generation=evidence.pre_generation,
        )

    def _protection_context_in(
        self,
        connection: sqlite3.Connection,
        request_id: str,
    ) -> tuple[sqlite3.Row, sqlite3.Row, sqlite3.Row, bool, tuple[ProtectionArtifact, ...]]:
        request_row = self._request_row(connection, request_id)
        self._require_restore_owner_in(connection, request_id)
        install_row, generation_row = self._validated_install_generation_in(connection)
        if not is_hex_id(request_row["generation"], 64):
            raise _store_invalid()
        if request_row["generation"] != generation_row["active_generation"]:
            raise errors.SystemRecoveryError(
                errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
                "系统恢复代际已变化，请重新确认后再操作",
                409,
            )
        if (
            connection.execute(
                "SELECT 1 FROM recovery_attempt WHERE request_id = ? OR status = 'in_progress' LIMIT 1",
                (request_id,),
            ).fetchone()
            is not None
        ):
            raise _stale("恢复请求存在回滚尝试，不能登记或确认保护集")
        if (
            generation_row["prepared_generation"] is not None
            or generation_row["prepared_counter"] is not None
            or generation_row["prepared_at"] is not None
            or generation_row["prepared_request_id"] is not None
        ):
            raise _stale("存在未解决的恢复代际准备记录")
        if _request_fence_schema_state(connection):
            if (
                connection.execute(
                    "SELECT 1 FROM recovery_request_fence WHERE request_id = ?", (request_id,)
                ).fetchone()
                is not None
            ):
                raise _store_invalid()
        codes = [code for code, _ in self._journal_entries_in(connection, request_id)]
        if "fence_committed" in codes or "auth_fenced" in codes:
            raise _store_invalid()
        active_counter = generation_row["active_counter"]
        if type(active_counter) is not int or not 0 <= active_counter < _MAX_FENCE_COUNTER:
            raise _store_invalid()
        present, artifacts = self._protection_registry_in(connection, install_row)
        return request_row, install_row, generation_row, present, artifacts

    def _retry_protection_artifact_in(
        self,
        connection: sqlite3.Connection,
        artifact: ProtectionArtifact,
        request_row: sqlite3.Row,
    ) -> ProtectionArtifact:
        phase = request_row["phase"]
        if artifact.state == "intent":
            if phase != "quiescent":
                raise _stale("当前恢复阶段不能重试保护集意图登记")
            return artifact
        if phase not in {"protection_verified", "staged_verified"}:
            raise _stale("当前恢复阶段不能重试保护集确认")
        codes = [code for code, _ in self._journal_entries_in(connection, artifact.request_id)]
        if any(code in {"fence_prepared", "fence_committed", "auth_fenced"} for code in codes):
            raise _stale("恢复请求存在代际栅栏历史，不能重试保护集确认")
        return artifact

    def register_protection_intent(self, request_id: str) -> ProtectionArtifact:
        _validate_hex(request_id, 32)
        now = self._now()
        with self._connect(write=True) as connection:
            request_row, install_row, generation_row, present, artifacts = self._protection_context_in(
                connection, request_id
            )
            existing = next((item for item in artifacts if item.request_id == request_id), None)
            if existing is not None:
                return self._retry_protection_artifact_in(connection, existing, request_row)
            if request_row["phase"] != "quiescent":
                raise _stale("只有已静默的恢复请求可以登记保护集意图")
            pair_rows = connection.execute(
                "SELECT * FROM recovery_retained_pair WHERE request_id = ? ORDER BY pair_id", (request_id,)
            ).fetchall()
            if len(pair_rows) > 1:
                raise _store_invalid("保留恢复代际记录不一致")
            if pair_rows:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REQUEST_CONFLICT,
                    "恢复请求已存在保留代际记录，拒绝重新登记保护集",
                    409,
                )
            if any(code == "protection_started" for code, _ in self._journal_entries_in(connection, request_id)):
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REQUEST_CONFLICT,
                    "恢复请求已存在未登记的保护集启动记录，拒绝重新登记保护集",
                    409,
                )
            protection_id = derive_protection_id(
                request_id=request_id,
                installation_id=install_row["installation_id"],
                control_id=install_row["control_id"],
                generation=request_row["generation"],
                counter=generation_row["active_counter"],
            )
            if any(item.protection_id == protection_id for item in artifacts):
                raise _store_invalid()
            self._require_retained_pair_capacity_in(connection)
            if not present:
                connection.execute(_PROTECTION_ARTIFACT_SQL)
                if not _protection_artifact_schema_state(connection):
                    raise _store_invalid()
            pair = self._insert_incomplete_retained_pair_in(connection, request_id, now)
            connection.execute(
                "INSERT INTO recovery_protection_artifact(protection_id,request_id,pair_id,state,"
                "installation_id,control_id,pre_counter,pre_generation,manifest_sha256,"
                "database_bytes,file_count,total_bytes,stored_bytes,created_at,verified_at)"
                " VALUES(?,?,?,'intent',?,?,?,?,NULL,NULL,NULL,NULL,NULL,?,NULL)",
                (
                    protection_id,
                    request_id,
                    pair.pair_id,
                    install_row["installation_id"],
                    install_row["control_id"],
                    generation_row["active_counter"],
                    request_row["generation"],
                    now,
                ),
            )
            self._append_journal_in(connection, request_id, "protection_started", now)
            row = connection.execute(
                "SELECT * FROM recovery_protection_artifact WHERE request_id = ?", (request_id,)
            ).fetchone()
            if row is None:
                raise _store_invalid()
            return self._decode_protection_artifact_in(connection, row, install_row)

    def complete_protection(
        self,
        request_id: str,
        *,
        protection_id: str,
        manifest_sha256: str,
        database_bytes: int,
        file_count: int,
        total_bytes: int,
        stored_bytes: int,
    ) -> ProtectionArtifact:
        _validate_hex(request_id, 32)
        _validate_hex(protection_id, 32)
        _validate_hex(manifest_sha256, 64)
        if not _protection_metrics_valid(database_bytes, file_count, total_bytes, stored_bytes):
            raise _invalid("保护集元数据不合法")
        now = self._now()
        with self._connect(write=True) as connection:
            request_row, install_row, _generation_row, present, artifacts = self._protection_context_in(
                connection, request_id
            )
            existing = next((item for item in artifacts if item.request_id == request_id), None)
            if not present or existing is None:
                raise _stale("恢复请求尚未登记保护集意图")
            if existing.protection_id != protection_id:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REQUEST_CONFLICT,
                    "保护集元数据与已登记内容不一致",
                    409,
                )
            if existing.state == "verified":
                self._retry_protection_artifact_in(connection, existing, request_row)
                if (
                    existing.manifest_sha256 != manifest_sha256
                    or existing.database_bytes != database_bytes
                    or existing.file_count != file_count
                    or existing.total_bytes != total_bytes
                    or existing.stored_bytes != stored_bytes
                ):
                    raise errors.SystemRecoveryError(
                        errors.SYSTEM_RECOVERY_REQUEST_CONFLICT,
                        "保护集元数据与已验证记录不一致",
                        409,
                    )
                return existing
            if request_row["phase"] != "quiescent":
                raise _stale("当前恢复阶段不能完成保护集确认")
            updated_artifact = connection.execute(
                "UPDATE recovery_protection_artifact SET state = 'verified', manifest_sha256 = ?,"
                " database_bytes = ?, file_count = ?, total_bytes = ?, stored_bytes = ?, verified_at = ?"
                " WHERE request_id = ? AND protection_id = ? AND pair_id = ? AND state = 'intent'",
                (
                    manifest_sha256,
                    database_bytes,
                    file_count,
                    total_bytes,
                    stored_bytes,
                    now,
                    request_id,
                    existing.protection_id,
                    existing.pair_id,
                ),
            )
            if updated_artifact.rowcount != 1:
                raise _stale("保护集登记状态已变化")
            updated_request = connection.execute(
                "UPDATE recovery_request SET phase = 'protection_verified', outcome = NULL, updated_at = ?"
                " WHERE request_id = ? AND phase = 'quiescent'",
                (now, request_id),
            )
            if updated_request.rowcount != 1:
                raise _stale("恢复请求状态已变化")
            self._append_journal_in(connection, request_id, "protection_verified", now)
            row = connection.execute(
                "SELECT * FROM recovery_protection_artifact WHERE request_id = ?", (request_id,)
            ).fetchone()
            if row is None:
                raise _store_invalid()
            return self._decode_protection_artifact_in(connection, row, install_row)

    def get_protection_artifact(self, request_id: str) -> ProtectionArtifact | None:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            present = _protection_artifact_schema_state(connection)
            if not present:
                self._request_exists(connection, request_id)
                return None
            install_row, _generation_row = self._validated_install_generation_in(connection)
            _present, artifacts = self._protection_registry_in(connection, install_row)
            self._request_exists(connection, request_id)
            return next((item for item in artifacts if item.request_id == request_id), None)

    def list_protection_artifacts(self, limit: int = MAX_PROJECTION_PAGE) -> ProtectionArtifactPage:
        _validate_limit(limit)
        with self._connect(write=False) as connection:
            present = _protection_artifact_schema_state(connection)
            if not present:
                return ProtectionArtifactPage(items=(), total=0, limit=limit)
            install_row, _generation_row = self._validated_install_generation_in(connection)
            _present, artifacts = self._protection_registry_in(connection, install_row)
            return ProtectionArtifactPage(
                items=artifacts[:limit],
                total=len(artifacts),
                limit=limit,
            )

    def list_protection_sources(self) -> tuple[ProtectionSource, ...]:
        """Eligible retained protections a later restore may select as its source.

        One read transaction under the same eligibility rule as publication,
        acceptance and staged publication. No registry present yields an empty
        tuple; ineligible rows are skipped; a pending generation change or a
        corrupt registry/row raises the closed control error. Eligible does not
        mean compatible with this app version.
        """
        with self._connect(write=False) as connection:
            if not _protection_artifact_schema_state(connection):
                return ()
            install_row, generation_row = self._validated_install_generation_in(connection)
            if generation_row["prepared_generation"] is not None:
                raise _stale("存在未解决的恢复代际准备记录")
            _present, artifacts = self._protection_registry_in(connection, install_row)
            sources: list[ProtectionSource] = []
            for artifact in artifacts:
                # Same rule as publish/accept/stage: a merely ineligible row is
                # skipped; a corrupt row or contradiction raises.
                try:
                    binding = self._protection_admission_in(
                        connection,
                        artifact.protection_id,
                        artifact.manifest_sha256 or "",
                        unavailable=_raise_protection_ineligible,
                    )
                except _ProtectionIneligible:
                    continue
                producer = connection.execute(
                    "SELECT outcome FROM recovery_request WHERE request_id = ?", (binding.producer_request_id,)
                ).fetchone()
                sources.append(
                    ProtectionSource(
                        protection_id=artifact.protection_id,
                        manifest_sha256=artifact.manifest_sha256 or "",
                        producer_request_id=binding.producer_request_id,
                        producer_outcome=producer["outcome"],
                        created_at=artifact.created_at,
                        verified_at=artifact.verified_at or "",
                        total_bytes=artifact.total_bytes or 0,
                        stored_bytes=artifact.stored_bytes or 0,
                    )
                )
            return tuple(sources)

    def read_artifact_metadata(self) -> RecoveryArtifactControlMetadata:
        with self._connect(write=False) as connection:
            install_row, generation_row = self._validated_install_generation_in(connection)
            if generation_row["active_counter"] > _MAX_FENCE_COUNTER:
                raise _store_invalid()
            if generation_row["prepared_generation"] is not None:
                raise _outcome_unknown()
            snapshot = GenerationSnapshot(
                installation_id=install_row["installation_id"],
                control_id=install_row["control_id"],
                counter=generation_row["active_counter"],
                generation=generation_row["active_generation"],
            )
            registry_present, artifacts = self._protection_registry_in(connection, install_row)
            protections = ProtectionArtifactPage(
                items=artifacts,
                total=len(artifacts),
                limit=MAX_PROJECTION_PAGE,
            )
            pairs = self._artifact_metadata_pairs_in(connection)
            fences = self._artifact_metadata_fences_in(connection, artifacts, pairs.items)
            result = RecoveryArtifactControlMetadata(
                snapshot=snapshot,
                registry_present=registry_present,
                protections=protections,
                pairs=pairs,
                fences=fences,
            )
        return result

    def _artifact_metadata_pairs_in(self, connection: sqlite3.Connection) -> RetainedPairPage:
        pair_count = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
        if pair_count > MAX_STORED_PAIRS:
            raise _store_invalid()
        rows = connection.execute(
            "SELECT * FROM recovery_retained_pair ORDER BY created_at, pair_id LIMIT ?",
            (MAX_STORED_PAIRS + 1,),
        ).fetchall()
        if len(rows) != pair_count:
            raise _store_invalid()
        pairs: list[RetainedPair] = []
        for row in rows:
            if not _retained_pair_binding_valid(row):
                raise _store_invalid()
            if (
                connection.execute(
                    "SELECT 1 FROM recovery_request WHERE request_id = ?", (row["request_id"],)
                ).fetchone()
                is None
            ):
                raise _store_invalid()
            pairs.append(self._pair_from_row(row))
        return RetainedPairPage(items=tuple(pairs), total=pair_count, limit=MAX_PROJECTION_PAGE)

    def _artifact_metadata_fences_in(
        self,
        connection: sqlite3.Connection,
        artifacts: tuple[ProtectionArtifact, ...],
        pairs: tuple[RetainedPair, ...],
    ) -> tuple[FenceObservation, ...]:
        request_ids: set[str] = set()
        for artifact in artifacts:
            if not is_hex_id(artifact.request_id, 32):
                raise _store_invalid()
            request_ids.add(artifact.request_id)
        for pair in pairs:
            if not is_hex_id(pair.request_id, 32):
                raise _store_invalid()
            request_ids.add(pair.request_id)
        observations: list[FenceObservation] = []
        for request_id in sorted(request_ids):
            exists = connection.execute("SELECT 1 FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()
            if exists is None:
                raise _store_invalid()
            journal_count = connection.execute(
                "SELECT COUNT(*) AS n FROM recovery_journal WHERE request_id = ?", (request_id,)
            ).fetchone()["n"]
            if journal_count > MAX_PROJECTION_PAGE:
                raise _history_unavailable()
            observations.append(
                FenceObservation(
                    request_id=request_id,
                    evidence=self._request_fence_in(connection, request_id),
                )
            )
        return tuple(observations)

    def count_retained_pairs_for_admission(self, request_id: str) -> int:
        _validate_hex(request_id, 32)
        with self._connect(write=False) as connection:
            self._request_exists(connection, request_id)
            self._require_restore_owner_in(connection, request_id)
            present = _protection_artifact_schema_state(connection)
            pair_count = connection.execute("SELECT COUNT(*) AS n FROM recovery_retained_pair").fetchone()["n"]
            if pair_count > MAX_STORED_PAIRS:
                raise _store_invalid()
            artifacts: tuple[ProtectionArtifact, ...] = ()
            if present:
                install_row, _generation_row = self._validated_install_generation_in(connection)
                _present, artifacts = self._protection_registry_in(connection, install_row)
            pair_rows = connection.execute(
                "SELECT * FROM recovery_retained_pair WHERE request_id = ? ORDER BY pair_id", (request_id,)
            ).fetchall()
            if len(pair_rows) > 1:
                raise _store_invalid("保留恢复代际记录不一致")
            own_artifact = next((item for item in artifacts if item.request_id == request_id), None)
            if not pair_rows:
                if own_artifact is not None:
                    raise _store_invalid()
                return pair_count
            pair_row = pair_rows[0]
            if not _retained_pair_binding_valid(pair_row):
                raise _store_invalid()
            if own_artifact is not None:
                if own_artifact.pair_id != pair_row["pair_id"]:
                    raise _store_invalid()
                if pair_row["state"] == "incomplete":
                    return pair_count - 1
            return pair_count

    # --- install / generation primitives (used by the generation provider)-

    def create_prepared_install(self) -> tuple[InstallRecord, GenerationRecord]:
        now = self._now()
        installation_id = secrets.token_hex(16)
        control_id = secrets.token_hex(16)
        generation_id = secrets.token_hex(32)
        with self._connect(write=True) as connection:
            _ensure_schema(connection)
            if connection.execute("SELECT 1 FROM recovery_install WHERE id = 1").fetchone() is not None:
                raise _stale("恢复安装已初始化或部分初始化")
            connection.execute(
                "INSERT INTO recovery_install(id,state,installation_id,control_id,created_at,"
                "initialized_at) VALUES(1,'prepared',?,?,?,NULL)",
                (installation_id, control_id, now),
            )
            connection.execute(
                "INSERT INTO recovery_generation(id,active_generation,active_counter,"
                "prepared_generation,prepared_counter,prepared_at,prepared_request_id,updated_at)"
                " VALUES(1,?,0,NULL,NULL,NULL,NULL,?)",
                (generation_id, now),
            )
            return (
                InstallRecord(
                    state="prepared",
                    installation_id=installation_id,
                    control_id=control_id,
                    created_at=now,
                    initialized_at=None,
                ),
                GenerationRecord(
                    active_generation=generation_id,
                    active_counter=0,
                    prepared_generation=None,
                    prepared_counter=None,
                    prepared_at=None,
                    prepared_request_id=None,
                    updated_at=now,
                ),
            )

    def _install_row(self, connection: sqlite3.Connection) -> sqlite3.Row:
        row = connection.execute("SELECT * FROM recovery_install WHERE id = 1").fetchone()
        if row is None:
            raise _not_initialized()
        return row

    def _install_record(self, row: sqlite3.Row) -> InstallRecord:
        return InstallRecord(
            state=row["state"],
            installation_id=row["installation_id"],
            control_id=row["control_id"],
            created_at=row["created_at"],
            initialized_at=row["initialized_at"],
        )

    def _generation_record(self, row: sqlite3.Row) -> GenerationRecord:
        return GenerationRecord(
            active_generation=row["active_generation"],
            active_counter=row["active_counter"],
            prepared_generation=row["prepared_generation"],
            prepared_counter=row["prepared_counter"],
            prepared_at=row["prepared_at"],
            prepared_request_id=row["prepared_request_id"],
            updated_at=row["updated_at"],
        )

    def read_install_and_generation(self) -> tuple[InstallRecord, GenerationRecord]:
        with self._connect(write=False) as connection:
            try:
                install_row = connection.execute("SELECT * FROM recovery_install WHERE id = 1").fetchone()
                generation_row = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
            except sqlite3.OperationalError as exc:
                raise _not_initialized() from exc
            if install_row is None or generation_row is None:
                raise _not_initialized()
            return self._install_record(install_row), self._generation_record(generation_row)

    def commit_install_initialized(self) -> GenerationSnapshot:
        now = self._now()
        with self._connect(write=True) as connection:
            install_row = self._install_row(connection)
            generation_row = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
            if generation_row is None:
                raise _store_invalid()
            if install_row["state"] != "prepared":
                raise _stale("恢复安装状态不允许初始提交")
            updated = connection.execute(
                "UPDATE recovery_install SET state = 'initialized', initialized_at = ?"
                " WHERE id = 1 AND state = 'prepared'",
                (now,),
            )
            if updated.rowcount != 1:
                raise _stale("恢复安装状态已变化")
            connection.execute("UPDATE recovery_generation SET updated_at = ? WHERE id = 1", (now,))
            return GenerationSnapshot(
                installation_id=install_row["installation_id"],
                control_id=install_row["control_id"],
                counter=generation_row["active_counter"],
                generation=generation_row["active_generation"],
            )

    def _require_fence_request_in(
        self,
        connection: sqlite3.Connection,
        request_id: str,
        generation_row: sqlite3.Row,
    ) -> sqlite3.Row:
        request_row = self._request_row(connection, request_id)
        if request_row["phase"] != "staged_verified":
            raise _stale("恢复请求阶段不允许准备或提交代际切换")
        self._require_restore_owner_in(connection, request_id)
        if request_row["generation"] != generation_row["active_generation"]:
            raise errors.SystemRecoveryError(
                errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
                "系统恢复代际已变化，请重新确认后再操作",
                409,
            )
        self._plans_ready_in(connection, request_id)
        return request_row

    def prepare_generation_fence(self, *, request_id: str | None = None) -> GenerationSnapshot:
        if request_id is not None:
            _validate_hex(request_id, 32)
        now = self._now()
        with self._connect(write=True) as connection:
            install_row = self._install_row(connection)
            generation_row = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
            if generation_row is None or install_row["state"] != "initialized":
                raise _not_initialized()
            if generation_row["prepared_generation"] is not None:
                raise _stale("存在未解决的恢复代际准备记录")
            if request_id is not None:
                self._require_fence_request_in(connection, request_id, generation_row)
            new_counter = generation_row["active_counter"] + 1
            new_generation = secrets.token_hex(32)
            updated = connection.execute(
                "UPDATE recovery_generation SET prepared_generation = ?, prepared_counter = ?,"
                " prepared_at = ?, prepared_request_id = ?, updated_at = ?"
                " WHERE id = 1 AND prepared_generation IS NULL",
                (new_generation, new_counter, now, request_id, now),
            )
            if updated.rowcount != 1:
                raise _stale("恢复代际准备状态已变化")
            if request_id is not None:
                self._append_journal_in(connection, request_id, "fence_prepared", now)
            return GenerationSnapshot(
                installation_id=install_row["installation_id"],
                control_id=install_row["control_id"],
                counter=new_counter,
                generation=new_generation,
            )

    def complete_generation_fence(
        self,
        *,
        expected_counter: int | None = None,
        expected_generation: str | None = None,
    ) -> GenerationSnapshot:
        now = self._now()
        with self._connect(write=True) as connection:
            install_row = self._install_row(connection)
            generation_row = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
            if generation_row is None or install_row["state"] != "initialized":
                raise _not_initialized()
            prepared_generation = generation_row["prepared_generation"]
            prepared_counter = generation_row["prepared_counter"]
            if prepared_generation is None or prepared_counter is None:
                raise _stale("没有已准备的恢复代际切换")
            if expected_counter is not None and prepared_counter != expected_counter:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际计数与准备记录不一致", 409
                )
            if expected_generation is not None and prepared_generation != expected_generation:
                raise errors.SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_GENERATION_MISMATCH, "恢复代际标识与准备记录不一致", 409
                )
            request_id = generation_row["prepared_request_id"]
            if request_id is not None:
                request_row = self._require_fence_request_in(connection, request_id, generation_row)
                self._record_request_fence_in(connection, install_row, generation_row, request_row, now)
            connection.execute(
                "UPDATE recovery_generation SET active_generation = ?, active_counter = ?,"
                " prepared_generation = NULL, prepared_counter = NULL, prepared_at = NULL,"
                " prepared_request_id = NULL, updated_at = ? WHERE id = 1",
                (prepared_generation, prepared_counter, now),
            )
            if request_id is not None:
                updated_request = connection.execute(
                    "UPDATE recovery_request SET phase = 'auth_fenced', outcome = NULL, updated_at = ?"
                    " WHERE request_id = ? AND phase = 'staged_verified'",
                    (now, request_id),
                )
                if updated_request.rowcount != 1:
                    raise _stale("恢复请求阶段已变化")
                self._append_journal_in(connection, request_id, "fence_committed", now)
                self._append_journal_in(connection, request_id, "auth_fenced", now)
            return GenerationSnapshot(
                installation_id=install_row["installation_id"],
                control_id=install_row["control_id"],
                counter=prepared_counter,
                generation=prepared_generation,
            )

    def _ensure_request_fence_in(self, connection: sqlite3.Connection) -> None:
        if not _request_fence_schema_state(connection):
            connection.execute(_REQUEST_FENCE_SQL)
            if not _request_fence_schema_state(connection):
                raise _store_invalid()

    def _record_request_fence_in(
        self,
        connection: sqlite3.Connection,
        install_row: sqlite3.Row,
        generation_row: sqlite3.Row,
        request_row: sqlite3.Row,
        now: str,
    ) -> None:
        request_id = request_row["request_id"]
        installation_id = install_row["installation_id"]
        control_id = install_row["control_id"]
        pre_generation = generation_row["active_generation"]
        pre_counter = generation_row["active_counter"]
        post_generation = generation_row["prepared_generation"]
        post_counter = generation_row["prepared_counter"]
        if not is_hex_id(request_id, 32):
            raise _store_invalid()
        if not is_hex_id(installation_id, 32) or not is_hex_id(control_id, 32):
            raise _store_invalid()
        if not is_hex_id(pre_generation, 64) or not is_hex_id(post_generation, 64):
            raise _store_invalid()
        if type(pre_counter) is not int or not 0 <= pre_counter < _MAX_FENCE_COUNTER:
            raise _store_invalid()
        if type(post_counter) is not int or post_counter != pre_counter + 1:
            raise _store_invalid()
        if post_generation == pre_generation or request_row["generation"] != pre_generation:
            raise _store_invalid()
        self._ensure_request_fence_in(connection)
        if (
            connection.execute("SELECT 1 FROM recovery_request_fence WHERE request_id = ?", (request_id,)).fetchone()
            is not None
        ):
            raise _store_invalid()
        if (
            connection.execute(
                "SELECT 1 FROM recovery_request_fence WHERE post_generation = ?", (post_generation,)
            ).fetchone()
            is not None
        ):
            raise _store_invalid()
        latest = connection.execute("SELECT MAX(post_counter) AS n FROM recovery_request_fence").fetchone()["n"]
        if latest is not None and latest >= post_counter:
            raise _store_invalid()
        connection.execute(
            "INSERT INTO recovery_request_fence(request_id,installation_id,control_id,pre_counter,"
            "pre_generation,post_counter,post_generation,committed_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                request_id,
                installation_id,
                control_id,
                pre_counter,
                pre_generation,
                post_counter,
                post_generation,
                now,
            ),
        )

    def abort_generation_fence(self) -> GenerationSnapshot:
        now = self._now()
        with self._connect(write=True) as connection:
            install_row = self._install_row(connection)
            generation_row = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
            if generation_row is None or install_row["state"] != "initialized":
                raise _not_initialized()
            if generation_row["prepared_generation"] is None:
                raise _stale("没有未完成的代际准备记录")
            prepared_request_id = generation_row["prepared_request_id"]
            if prepared_request_id is not None:
                request_row = self._request_row(connection, prepared_request_id)
                if request_row["phase"] in TERMINAL_PHASES:
                    raise _stale("恢复请求已进入终态，不能清除未完成的代际准备")
            connection.execute(
                "UPDATE recovery_generation SET prepared_generation = NULL, prepared_counter = NULL,"
                " prepared_at = NULL, prepared_request_id = NULL, updated_at = ? WHERE id = 1",
                (now,),
            )
            return GenerationSnapshot(
                installation_id=install_row["installation_id"],
                control_id=install_row["control_id"],
                counter=generation_row["active_counter"],
                generation=generation_row["active_generation"],
            )

    # --- coarse maintenance status ---------------------------------------

    def full_backup_active(self) -> bool:
        """True while a full backup owns the operation slot.

        Reads inside a write transaction, so a backup claim that has not committed yet is waited for.
        """
        with self._connect(write=True) as connection:
            return connection.execute("SELECT 1 FROM owner WHERE id = 1 AND kind = 'full'").fetchone() is not None

    def maintenance_status(self) -> str:
        with self._connect(write=False) as connection:
            owner = connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone()
            if owner is None or owner["kind"] != "restore":
                return "normal"
            request = connection.execute(
                "SELECT phase, outcome FROM recovery_request WHERE request_id = ?",
                (owner["run_id"],),
            ).fetchone()
            if request is None:
                return "recovery_blocked"
            if request["phase"] == "blocked" or request["outcome"] == "blocked":
                return "recovery_blocked"
            return "recovery_in_progress"


def plans_complete(kinds: set[str]) -> bool:
    return set(PLAN_KINDS).issubset(kinds)


def _protection_artifact_schema_state(connection: sqlite3.Connection) -> bool:
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master"
        " WHERE (name COLLATE NOCASE = ? OR tbl_name COLLATE NOCASE = ?) AND type IN ('table', 'index', 'view')",
        ("recovery_protection_artifact", "recovery_protection_artifact"),
    ).fetchall()
    if not rows:
        return False
    if any(row["type"] == "view" for row in rows):
        raise _store_invalid()
    if len(rows) != 4:
        raise _store_invalid()
    tables = [row for row in rows if row["type"] == "table"]
    indexes = [row for row in rows if row["type"] == "index"]
    if len(tables) != 1 or len(indexes) != 3:
        raise _store_invalid()
    table = tables[0]
    if table["name"] != "recovery_protection_artifact" or table["tbl_name"] != "recovery_protection_artifact":
        raise _store_invalid()
    sql = table["sql"]
    if type(sql) is not str or " ".join(sql.split()) != _PROTECTION_ARTIFACT_CANONICAL_SQL:
        raise _store_invalid()
    names: set[str] = set()
    for index in indexes:
        name = index["name"]
        if (
            type(name) is not str
            or name not in _PROTECTION_ARTIFACT_AUTOINDEXES
            or index["tbl_name"] != "recovery_protection_artifact"
            or index["sql"] is not None
        ):
            raise _store_invalid()
        names.add(name)
    if names != _PROTECTION_ARTIFACT_AUTOINDEXES:
        raise _store_invalid()
    return True


def _request_fence_schema_state(connection: sqlite3.Connection) -> bool:
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master"
        " WHERE (name COLLATE NOCASE = ? OR tbl_name COLLATE NOCASE = ?) AND type IN ('table', 'index', 'view')",
        ("recovery_request_fence", "recovery_request_fence"),
    ).fetchall()
    if not rows:
        return False
    if any(row["type"] == "view" for row in rows):
        raise _store_invalid()
    if len(rows) != 4:
        raise _store_invalid()
    tables = [row for row in rows if row["type"] == "table"]
    indexes = [row for row in rows if row["type"] == "index"]
    if len(tables) != 1 or len(indexes) != 3:
        raise _store_invalid()
    table = tables[0]
    if table["name"] != "recovery_request_fence" or table["tbl_name"] != "recovery_request_fence":
        raise _store_invalid()
    sql = table["sql"]
    if type(sql) is not str or " ".join(sql.split()) != _REQUEST_FENCE_CANONICAL_SQL:
        raise _store_invalid()
    names: set[str] = set()
    for index in indexes:
        name = index["name"]
        if (
            type(name) is not str
            or name not in _REQUEST_FENCE_AUTOINDEXES
            or index["tbl_name"] != "recovery_request_fence"
            or index["sql"] is not None
        ):
            raise _store_invalid()
        names.add(name)
    if names != _REQUEST_FENCE_AUTOINDEXES:
        raise _store_invalid()
    return True


def _pair_removal_schema_state(connection: sqlite3.Connection) -> bool:
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master"
        " WHERE (name COLLATE NOCASE = ? OR tbl_name COLLATE NOCASE = ?) AND type IN ('table', 'index', 'view')",
        ("recovery_pair_removal", "recovery_pair_removal"),
    ).fetchall()
    if not rows:
        return False
    if any(row["type"] == "view" for row in rows):
        raise _store_invalid()
    if len(rows) != 4:
        raise _store_invalid()
    tables = [row for row in rows if row["type"] == "table"]
    indexes = [row for row in rows if row["type"] == "index"]
    if len(tables) != 1 or len(indexes) != 3:
        raise _store_invalid()
    table = tables[0]
    if table["name"] != "recovery_pair_removal" or table["tbl_name"] != "recovery_pair_removal":
        raise _store_invalid()
    sql = table["sql"]
    if type(sql) is not str or " ".join(sql.split()) != _PAIR_REMOVAL_CANONICAL_SQL:
        raise _store_invalid()
    names: set[str] = set()
    for index in indexes:
        name = index["name"]
        if (
            type(name) is not str
            or name not in _PAIR_REMOVAL_AUTOINDEXES
            or index["tbl_name"] != "recovery_pair_removal"
            or index["sql"] is not None
        ):
            raise _store_invalid()
        names.add(name)
    if names != _PAIR_REMOVAL_AUTOINDEXES:
        raise _store_invalid()
    return True


def _pair_removal_from_row(row: sqlite3.Row) -> PairRemoval:
    pair_id = row["pair_id"]
    request_id = row["request_id"]
    protection_id = row["protection_id"]
    created_at = row["created_at"]
    requested_at = row["requested_at"]
    removed_at = row["removed_at"]
    if not is_hex_id(pair_id, 32) or not is_hex_id(request_id, 32):
        raise _store_invalid()
    if protection_id is not None and not is_hex_id(protection_id, 32):
        raise _store_invalid()
    if not _valid_timestamp(created_at) or not _valid_timestamp(requested_at):
        raise _store_invalid()
    if removed_at is not None and not _valid_timestamp(removed_at):
        raise _store_invalid()
    return PairRemoval(
        pair_id=pair_id,
        request_id=request_id,
        protection_id=protection_id,
        created_at=created_at,
        requested_at=requested_at,
        removed_at=removed_at,
    )


def _request_fence_from_row(
    row: sqlite3.Row,
    request_id: str,
    install_row: sqlite3.Row,
    request_row: sqlite3.Row,
) -> RequestFenceEvidence:
    stored_request_id = row["request_id"]
    installation_id = row["installation_id"]
    control_id = row["control_id"]
    pre_counter = row["pre_counter"]
    pre_generation = row["pre_generation"]
    post_counter = row["post_counter"]
    post_generation = row["post_generation"]
    committed_at = row["committed_at"]
    if not is_hex_id(stored_request_id, 32) or stored_request_id != request_id:
        raise _store_invalid()
    if (
        not is_hex_id(installation_id, 32)
        or installation_id != install_row["installation_id"]
        or not is_hex_id(control_id, 32)
        or control_id != install_row["control_id"]
    ):
        raise _store_invalid()
    if type(pre_counter) is not int or not 0 <= pre_counter <= _MAX_FENCE_COUNTER:
        raise _store_invalid()
    if type(post_counter) is not int or post_counter != pre_counter + 1:
        raise _store_invalid()
    if not is_hex_id(pre_generation, 64) or pre_generation != request_row["generation"]:
        raise _store_invalid()
    if not is_hex_id(post_generation, 64) or post_generation == pre_generation:
        raise _store_invalid()
    if not _valid_timestamp(committed_at):
        raise _store_invalid()
    return RequestFenceEvidence(
        request_id=stored_request_id,
        installation_id=installation_id,
        control_id=control_id,
        pre_counter=pre_counter,
        pre_generation=pre_generation,
        post_counter=post_counter,
        post_generation=post_generation,
        committed_at=committed_at,
    )


def _validate_pre_fence_journal(codes: list[str], phase: str) -> None:
    if not codes or codes[0] != "accepted":
        raise _store_invalid()
    stage = 0
    seen_aborted = False
    for index, code in enumerate(codes):
        if code in _PRE_SEQUENCE:
            if seen_aborted or stage >= len(_PRE_SEQUENCE) or code != _PRE_SEQUENCE[stage]:
                raise _store_invalid()
            stage += 1
        elif code == "aborted_before_switch":
            if seen_aborted or stage == 0 or index != len(codes) - 1:
                raise _store_invalid()
            seen_aborted = True
        elif code == "fence_prepared":
            if stage != len(_PRE_SEQUENCE):
                raise _store_invalid()
        elif code in {"plan_recorded", "protection_started"}:
            continue
        else:
            raise _store_invalid()
    if phase == "aborted_before_switch":
        if not seen_aborted:
            raise _store_invalid()
    elif seen_aborted or stage != _PRE_SEQUENCE.index(phase) + 1:
        raise _store_invalid()


def _validate_post_fence_journal(entries: list[tuple[str, str]], phase: str, committed_at: str) -> None:
    codes = [code for code, _ in entries]
    if codes.count("fence_committed") != 1 or codes.count("auth_fenced") != 1:
        raise _store_invalid()
    commit_index = codes.index("fence_committed")
    if commit_index + 1 >= len(codes) or codes[commit_index + 1] != "auth_fenced":
        raise _store_invalid()
    for code, occurred_at in entries:
        if code in {"fence_committed", "auth_fenced"} and occurred_at != committed_at:
            raise _store_invalid()
    if not _validate_pre_fence_prefix(codes[:commit_index]):
        raise _store_invalid()
    _validate_post_auth_tail(codes[commit_index + 2 :], phase)


def _validate_pre_fence_prefix(pre_codes: list[str]) -> bool:
    if not pre_codes or pre_codes[0] != "accepted":
        return False
    stage = 0
    prepared_count = 0
    for code in pre_codes:
        if code in _PRE_SEQUENCE:
            if stage >= len(_PRE_SEQUENCE) or code != _PRE_SEQUENCE[stage]:
                return False
            stage += 1
        elif code == "fence_prepared":
            if stage != len(_PRE_SEQUENCE):
                return False
            prepared_count += 1
        elif code in {"plan_recorded", "protection_started"}:
            continue
        else:
            return False
    return stage == len(_PRE_SEQUENCE) and prepared_count >= 1


def _validate_post_auth_tail(tail: list[str], phase: str) -> None:
    switch_stage = 0
    rollback_started = False
    rollback_verified = False
    pending_rolled_back = False
    outcome: str | None = None
    for code in tail:
        if outcome is not None:
            raise _store_invalid()
        if pending_rolled_back and code != "rolled_back":
            raise _store_invalid()
        if code == "switching":
            if rollback_started or switch_stage != 0:
                raise _store_invalid()
            switch_stage = 1
        elif code == "verifying":
            if rollback_started or switch_stage != 1:
                raise _store_invalid()
            switch_stage = 2
        elif code == "completed":
            if rollback_started or switch_stage != 2:
                raise _store_invalid()
            outcome = "completed"
        elif code == "rolling_back":
            if rollback_started:
                raise _store_invalid()
            rollback_started = True
        elif code in {"rollback_attempt_started", "rollback_attempt_failed"}:
            if not rollback_started or rollback_verified:
                raise _store_invalid()
        elif code == "rollback_attempt_verified":
            if not rollback_started or rollback_verified:
                raise _store_invalid()
            rollback_verified = True
            pending_rolled_back = True
        elif code == "rolled_back":
            if not rollback_verified:
                raise _store_invalid()
            pending_rolled_back = False
            outcome = "rolled_back"
        elif code == "blocked":
            if not rollback_started or rollback_verified:
                raise _store_invalid()
            outcome = "blocked"
        elif code in {"switch_intent_recorded", "switch_intent_completed", "protection_started"}:
            if rollback_verified:
                raise _store_invalid()
        else:
            raise _store_invalid()
    if pending_rolled_back:
        raise _store_invalid()
    matches = {
        "auth_fenced": not rollback_started and outcome is None and switch_stage == 0,
        "switching": not rollback_started and outcome is None and switch_stage == 1,
        "verifying": not rollback_started and outcome is None and switch_stage == 2,
        "completed": outcome == "completed",
        "rolling_back": rollback_started and outcome is None and not rollback_verified,
        "rolled_back": outcome == "rolled_back" and rollback_verified,
        "blocked": outcome == "blocked" and not rollback_verified,
    }
    if not matches.get(phase, False):
        raise _store_invalid()


def _outcome_unknown() -> SystemRecoveryError:
    return errors.outcome_unknown()


# --- read-only control probe (never creates sidecars or control files) ----


def _validate_probe_root(root: Path) -> int:
    try:
        with storage._walk_trusted(root, create=False) as descriptor:
            info = os.fstat(descriptor)
            if stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid():
                raise _store_invalid("恢复控制根目录权限不安全")
            return os.dup(descriptor)
    except SystemBackupError as exc:
        raise _store_invalid("恢复控制根目录不可安全访问") from exc
    except OSError as exc:
        raise _store_invalid("恢复控制根目录不可访问") from exc


def _validate_probe_entry(name: str, dir_fd: int, *, missing_ok: bool) -> os.stat_result | None:
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        if missing_ok:
            return None
        raise _store_invalid("恢复控制文件不存在") from None
    except OSError as exc:
        raise _store_invalid("恢复控制文件不可访问") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _store_invalid("恢复控制文件不合法")
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise _store_invalid("恢复控制文件权限不安全")
    return info


def _open_probe_connection(dir_fd: int) -> sqlite3.Connection:
    # Normal SQLite read-only locking/change detection; immutable=1 is invalid for
    # a live mutable control file. SQLite may create trusted 0600 -wal/-shm
    # sidecars in the private root; it never creates/reinitializes the control
    # file or opens the business DB.
    uri = f"file:/proc/self/fd/{dir_fd}/control.sqlite3?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=10.0)
        connection.row_factory = sqlite3.Row
        return connection
    except sqlite3.Error as exc:
        raise _store_invalid("恢复控制数据库不可读取") from exc


def _probe_records(connection: sqlite3.Connection, tables: set[str]) -> ControlProbe:
    if "policy" in tables:
        policy = connection.execute("SELECT generation FROM policy WHERE id = 1").fetchone()
        if policy is None:
            raise _store_invalid()
    c7_present = _C7_TABLES.issubset(tables)
    c8_tables_present = any(name.startswith("recovery_") for name in tables)
    if not c7_present and not c8_tables_present:
        raise _store_invalid()
    install = None
    if "recovery_install" in tables:
        row = connection.execute("SELECT * FROM recovery_install WHERE id = 1").fetchone()
        if row is not None:
            if row["state"] not in {"prepared", "initialized"}:
                raise _store_invalid()
            if not is_hex_id(row["installation_id"], 32) or not is_hex_id(row["control_id"], 32):
                raise _store_invalid()
            install = InstallRecord(
                state=row["state"],
                installation_id=row["installation_id"],
                control_id=row["control_id"],
                created_at=row["created_at"],
                initialized_at=row["initialized_at"],
            )
    generation = None
    if "recovery_generation" in tables:
        row = connection.execute("SELECT * FROM recovery_generation WHERE id = 1").fetchone()
        if row is not None:
            if not is_hex_id(row["active_generation"], 64) or type(row["active_counter"]) is not int:
                raise _store_invalid()
            if row["active_counter"] < 0:
                raise _store_invalid()
            if row["prepared_generation"] is not None:
                if not is_hex_id(row["prepared_generation"], 64):
                    raise _store_invalid()
                if type(row["prepared_counter"]) is not int or row["prepared_counter"] < 0:
                    raise _store_invalid()
            generation = GenerationRecord(
                active_generation=row["active_generation"],
                active_counter=row["active_counter"],
                prepared_generation=row["prepared_generation"],
                prepared_counter=row["prepared_counter"],
                prepared_at=row["prepared_at"],
                prepared_request_id=row["prepared_request_id"],
                updated_at=row["updated_at"],
            )
    active_request_pending = False
    if "recovery_request" in tables and "recovery_journal" in tables:
        placeholders = ",".join("?" for _ in TERMINAL_PHASES)
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM recovery_request r WHERE r.phase NOT IN ("
            + placeholders
            + ") AND EXISTS (SELECT 1 FROM recovery_journal j WHERE j.request_id = r.request_id)",
            tuple(sorted(TERMINAL_PHASES)),
        ).fetchone()
        active_request_pending = row["n"] > 0
    return ControlProbe(
        present=True,
        c7_present=c7_present,
        c8_tables_present=c8_tables_present,
        install=install,
        generation=generation,
        active_request_pending=active_request_pending,
    )


def probe_control(config: AppConfig) -> ControlProbe:
    """Inspect the control database through one normal read-only transaction.

    Never creates/reinitializes a missing control file or opens the business DB.
    A normal SQLite read-only WAL open may create trusted 0600 ``-wal``/``-shm``
    sidecars in the private control root; B's single-process lifecycle lock is
    still required and is not provided by this class's per-instance state.
    """
    root = Path(os.path.abspath(config.system_backup_root))
    if not os.path.lexists(root):
        return ControlProbe(False, False, False, None, None, False)
    dir_fd = _validate_probe_root(root)
    try:
        control_info = _validate_probe_entry("control.sqlite3", dir_fd, missing_ok=True)
        if control_info is None:
            entries = os.listdir(dir_fd)
            if entries:
                raise _store_invalid("恢复控制目录存在意外内容")
            return ControlProbe(False, False, False, None, None, False)
        if control_info.st_size == 0:
            raise _store_invalid("恢复控制数据库为空")
        has_wal = False
        for suffix in _CONTROL_COMPANIONS:
            info = _validate_probe_entry("control.sqlite3" + suffix, dir_fd, missing_ok=True)
            if info is not None:
                if suffix == "-wal":
                    has_wal = True
                elif suffix == "-shm" and not has_wal:
                    raise _store_invalid("恢复控制伴随文件不完整")
        if has_wal and _validate_probe_entry("control.sqlite3-shm", dir_fd, missing_ok=True) is None:
            raise _store_invalid("恢复控制伴随文件不完整")
        connection = _open_probe_connection(dir_fd)
        try:
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("BEGIN")
            try:
                tables = {
                    row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                return _probe_records(connection, tables)
            finally:
                try:
                    connection.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
        except sqlite3.Error as exc:
            raise _store_invalid("恢复控制数据库不合法") from exc
        finally:
            connection.close()
    finally:
        os.close(dir_fd)


def _full_set_admission_in(
    connection: sqlite3.Connection,
    target_id: str,
    expected_manifest_sha256: str,
    *,
    unavailable: Callable[[], SystemRecoveryError],
) -> None:
    expected_columns = {
        "set_catalog": {
            "set_id": "TEXT",
            "run_id": "TEXT",
            "origin": "TEXT",
            "captured_at": "TEXT",
            "completed_at": "TEXT",
            "byte_count": "INTEGER",
            "project_count": "INTEGER",
            "active_project_count": "INTEGER",
            "manifest_sha256": "TEXT",
            "usable": "INTEGER",
            "protected_reasons": "TEXT",
            "cleanup_complete": "INTEGER",
        },
        "run": {
            "run_id": "TEXT",
            "origin": "TEXT",
            "status": "TEXT",
            "actor_user_id": "INTEGER",
            "actor_username": "TEXT",
            "auth_version": "INTEGER",
            "request_id": "TEXT",
            "input_hash": "TEXT",
            "created_at": "TEXT",
            "capture_started_at": "TEXT",
            "capture_completed_at": "TEXT",
            "completed_at": "TEXT",
            "set_id": "TEXT",
            "error_code": "TEXT",
            "error_detail": "TEXT",
        },
        "tombstone": {
            "set_id": "TEXT",
            "created_at": "TEXT",
            "residual_bytes": "INTEGER",
        },
    }
    for table, expected in expected_columns.items():
        columns = connection.execute(f"PRAGMA table_info({table})").fetchall()
        actual = {row["name"]: str(row["type"]).upper() for row in columns}
        if actual != expected:
            raise _store_invalid()
    rows = connection.execute(
        "SELECT c.set_id AS catalog_set_id, c.run_id AS catalog_run_id,"
        " c.origin AS catalog_origin, c.manifest_sha256 AS catalog_manifest_sha256,"
        " c.usable AS catalog_usable, c.cleanup_complete AS catalog_cleanup_complete,"
        " r.run_id AS run_run_id, r.origin AS run_origin, r.status AS run_status,"
        " r.set_id AS run_set_id"
        " FROM set_catalog c LEFT JOIN run r ON r.run_id = c.run_id"
        " WHERE c.set_id = ? LIMIT 2",
        (target_id,),
    ).fetchall()
    if len(rows) > 1:
        raise _store_invalid()
    if not rows:
        raise unavailable()
    row = rows[0]
    if row["catalog_set_id"] != target_id:
        raise _store_invalid()
    catalog_run_id = row["catalog_run_id"]
    catalog_origin = row["catalog_origin"]
    catalog_manifest = row["catalog_manifest_sha256"]
    catalog_usable = row["catalog_usable"]
    catalog_cleanup = row["catalog_cleanup_complete"]
    if not is_hex_id(catalog_run_id, 32):
        raise _store_invalid()
    if type(catalog_origin) is not str or catalog_origin not in {"manual", "scheduled"}:
        raise _store_invalid()
    if type(catalog_manifest) is not str or not is_hex_id(catalog_manifest, 64):
        raise _store_invalid()
    if type(catalog_usable) is not int or catalog_usable not in (0, 1):
        raise _store_invalid()
    if type(catalog_cleanup) is not int or catalog_cleanup not in (0, 1):
        raise _store_invalid()
    if row["run_run_id"] is None:
        raise unavailable()
    run_run_id = row["run_run_id"]
    run_origin = row["run_origin"]
    run_status = row["run_status"]
    run_set_id = row["run_set_id"]
    if not is_hex_id(run_run_id, 32) or run_run_id != catalog_run_id:
        raise _store_invalid()
    if type(run_origin) is not str or run_origin not in {"manual", "scheduled"}:
        raise _store_invalid()
    if type(run_status) is not str or run_status not in {
        "accepted",
        "capturing",
        "rendering",
        "verifying",
        "publishing",
        "complete",
        "failed",
        "interrupted",
        "cancelled",
    }:
        raise _store_invalid()
    if run_set_id is not None and not is_hex_id(run_set_id, 32):
        raise _store_invalid()
    if catalog_usable != 1 or catalog_cleanup != 1:
        raise unavailable()
    if catalog_manifest != expected_manifest_sha256:
        raise unavailable()
    if catalog_origin != run_origin:
        raise unavailable()
    if run_status != "complete":
        raise unavailable()
    if run_set_id != target_id:
        raise unavailable()
    if connection.execute("SELECT 1 FROM tombstone WHERE set_id = ? LIMIT 1", (target_id,)).fetchone() is not None:
        raise unavailable()
