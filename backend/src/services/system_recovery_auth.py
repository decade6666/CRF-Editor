"""C8 D1 runtime recovery auth binding, target proof, activation transform and readiness.

This module is the public D contract surface. It deliberately does not change the
central JWT issuer/decoder or the login routes; D2 wires that cutover after B owns
the auth bridge. No function here reads global configuration, heals accounts,
opens a new database connection, commits, rolls back, or writes secrets.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import sqlite3
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

from src.services import system_recovery_types as recovery_types

if TYPE_CHECKING:
    from src.services.system_recovery_bootstrap import ApplicationBootstrapSession
    from src.services.system_recovery_control import SystemRecoveryControl

logger = logging.getLogger(__name__)

# --- public contract constants -------------------------------------------

RECOVERY_GENERATION_CLAIM = "recovery_generation"
MODE_GENERATION = "generation"
MODE_LEGACY_UNAVAILABLE = "legacy_unavailable"

RECOVERY_AUTH_UNBOUND = "RECOVERY_AUTH_UNBOUND"
RECOVERY_AUTH_BLOCKED = "RECOVERY_AUTH_BLOCKED"
RECOVERY_AUTH_INVALID_REGISTRATION = "RECOVERY_AUTH_INVALID_REGISTRATION"
RECOVERY_AUTH_INVALID_CONTEXT = "RECOVERY_AUTH_INVALID_CONTEXT"
RECOVERY_AUTH_PROCESS_CHANGED = "RECOVERY_AUTH_PROCESS_CHANGED"
RECOVERY_AUTH_LIFECYCLE_LOST = "RECOVERY_AUTH_LIFECYCLE_LOST"
RECOVERY_AUTH_GENERATION_CHANGED = "RECOVERY_AUTH_GENERATION_CHANGED"
RECOVERY_AUTH_TOKEN_CLAIM_MISSING = "RECOVERY_AUTH_TOKEN_CLAIM_MISSING"
RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH = "RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH"
RECOVERY_AUTH_PROOF_INPUT_INVALID = "RECOVERY_AUTH_PROOF_INPUT_INVALID"
RECOVERY_AUTH_PROOF_DENIED = "RECOVERY_AUTH_PROOF_DENIED"
RECOVERY_AUTH_TRANSACTION_REQUIRED = "RECOVERY_AUTH_TRANSACTION_REQUIRED"
RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED = "RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED"
RECOVERY_AUTH_LOCK_UNAVAILABLE = "RECOVERY_AUTH_LOCK_UNAVAILABLE"
RECOVERY_AUTH_READINESS_FAILED = "RECOVERY_AUTH_READINESS_FAILED"

_DETAILS: dict[str, str] = {
    RECOVERY_AUTH_UNBOUND: "recovery auth runtime is not bound",
    RECOVERY_AUTH_BLOCKED: "recovery auth runtime is blocked",
    RECOVERY_AUTH_INVALID_REGISTRATION: "recovery auth registration is invalid",
    RECOVERY_AUTH_INVALID_CONTEXT: "recovery auth context is invalid",
    RECOVERY_AUTH_PROCESS_CHANGED: "recovery auth process identity changed",
    RECOVERY_AUTH_LIFECYCLE_LOST: "recovery auth lifecycle is no longer valid",
    RECOVERY_AUTH_GENERATION_CHANGED: "recovery auth generation changed; revalidate",
    RECOVERY_AUTH_TOKEN_CLAIM_MISSING: "recovery token generation claim is missing",
    RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH: "recovery token generation claim does not match",
    RECOVERY_AUTH_PROOF_INPUT_INVALID: "recovery target admin proof input is invalid",
    RECOVERY_AUTH_PROOF_DENIED: "recovery target admin proof denied",
    RECOVERY_AUTH_TRANSACTION_REQUIRED: "recovery security transform requires caller transaction",
    RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED: "recovery security transform failed",
    RECOVERY_AUTH_READINESS_FAILED: "recovery activated admin readiness check failed",
    RECOVERY_AUTH_LOCK_UNAVAILABLE: "recovery lifecycle lock check unavailable",
}

_ALLOWED_DIRECTIONS = frozenset(recovery_types.PLAN_KINDS)
_ADMIN_COLUMNS = "id, username, hashed_password, is_admin, auth_version, created_at"
_PROOF_COLUMNS = "id, username, hashed_password, is_admin"


class RecoveryAuthError(RuntimeError):
    """D1 closed failure type with fixed generic details (never echoes secrets)."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        self.code = code
        self.detail = detail if detail is not None else _DETAILS.get(code, "recovery auth failed")
        super().__init__(self.detail)


def _fail(code: str) -> RecoveryAuthError:
    return RecoveryAuthError(code, _DETAILS[code])


@dataclass(frozen=True)
class RecoveryAuthContext:
    """Frozen runtime binding context; never client-supplied authority."""

    mode: str
    binding_id: str
    pid: int
    snapshot: recovery_types.GenerationSnapshot | None = None


@dataclass(frozen=True)
class TargetProofSourceContext:
    """Source-bound trusted proof context supplied by the recovery coordinator."""

    actor: recovery_types.RecoveryActor
    expected_generation: recovery_types.GenerationSnapshot
    target_kind: str
    target_id: str
    expected_manifest_sha256: str
    reserved_admin_username: str


@dataclass(frozen=True)
class ActivatedAdminExpectation:
    """Fixed plan/account expectation bound into the frozen restore/rollback plan."""

    direction: str
    request_id: str
    plan_id: str
    plan_sha256: str
    binding_digest: str
    principal_user_id: int
    principal_username: str
    account_digest: str
    target_proof: recovery_types.TargetAdminProof | None = None


@dataclass(frozen=True)
class ActivatedAdminReadiness:
    """Safe read-only readiness metadata for the activated direction's admin."""

    direction: str
    request_id: str
    plan_id: str
    plan_sha256: str
    binding_digest: str
    principal_user_id: int
    principal_username: str
    account_digest: str
    generation: str
    counter: int


# --- runtime binding registry -------------------------------------------

_registry_lock = threading.RLock()
_bindings: list["RecoveryAuthBinding"] = []


def _is_real_int(value: object) -> bool:
    return type(value) is int


def _is_hex(value: object, length: int) -> bool:
    return recovery_types.is_hex_id(value, length)


def _is_generation_snapshot(value: object) -> bool:
    if not isinstance(value, recovery_types.GenerationSnapshot):
        return False
    return (
        _is_hex(value.installation_id, recovery_types.MAX_HEX_ID)
        and _is_hex(value.control_id, recovery_types.MAX_HEX_ID)
        and _is_real_int(value.counter)
        and value.counter >= 0
        and _is_hex(value.generation, recovery_types.MAX_HEX_DIGEST)
    )


def _is_legacy_unavailable_session(session: Any) -> bool:
    from src.services.system_recovery_bootstrap import (
        NORMAL_UNAVAILABLE_REASONS,
        ApplicationBootstrapSession,
        RecoveryCapability,
    )

    if not isinstance(session, ApplicationBootstrapSession):
        return False
    if session.mode != "normal_unavailable":
        return False
    if session.state != "unavailable" or session.reason_code not in NORMAL_UNAVAILABLE_REASONS:
        return False
    if not session.starts_business or session.audit_only:
        return False
    if not isinstance(session.capability, RecoveryCapability) or session.capability.available:
        return False
    if session.provider is not None or session.lock is not None or session.controller is not None:
        return False
    if session.snapshot is not None:
        return False
    capability = session.capability
    if session.reason_code == "unsupported_platform":
        return capability.supported_platform is False
    return capability.supported_platform is True and capability.supported_filesystems is False


def _legacy_session_valid_for_binding(session: Any) -> bool:
    return _is_legacy_unavailable_session(session)


class RecoveryAuthBinding:
    """One registered verified runtime binding; topmost registered binding wins."""

    def __init__(
        self,
        *,
        session: Any,
        mode: str,
        session_mode: str,
        snapshot: recovery_types.GenerationSnapshot | None,
        provider: Any,
        lock: Any,
        validate_lifecycle: Callable[[], None],
        close_admission: Callable[[], None],
    ) -> None:
        self._session = session
        self._mode = mode
        self._session_mode = session_mode
        self._snapshot = snapshot
        self._provider = provider
        self._lock = lock
        self._validate_lifecycle = validate_lifecycle
        self._close_admission = close_admission
        self._pid = os.getpid()
        self._binding_id = secrets.token_hex(16)
        self._closed = False
        self._invalid_code: str | None = None
        self._close_lock = threading.Lock()
        self._admission_closed = False

    @property
    def binding_id(self) -> str:
        return self._binding_id

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> "RecoveryAuthBinding":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def close(self) -> None:
        with _registry_lock:
            self._closed = True
            if self in _bindings:
                _bindings.remove(self)

    def _invalidate(self, code: str) -> None:
        with self._close_lock:
            if self._invalid_code is None:
                self._invalid_code = code
            should_close = not self._admission_closed
            self._admission_closed = True
        if should_close:
            try:
                self._close_admission()
            except Exception:  # noqa: BLE001 - callback failure must not bypass fail-closed
                logger.warning("recovery auth close_admission callback failed")

    def _raise_invalid(self, code: str) -> None:
        self._invalidate(code)
        raise _fail(code)

    def _validate_once(self) -> None:
        from src.services.system_recovery_bootstrap import ProcessLockCheckUnavailable

        try:
            self._validate_lifecycle()
        except ProcessLockCheckUnavailable as exc:
            raise _fail(RECOVERY_AUTH_LOCK_UNAVAILABLE) from exc
        except Exception as exc:  # noqa: BLE001 - lifecycle loss is fail-closed
            self._invalidate(RECOVERY_AUTH_LIFECYCLE_LOST)
            raise _fail(RECOVERY_AUTH_LIFECYCLE_LOST) from exc

    def _resolve_generation(self) -> RecoveryAuthContext:
        from src.services.system_recovery_generation import SystemRecoveryGenerationProvider

        session = self._session
        if (
            not isinstance(session.provider, SystemRecoveryGenerationProvider)
            or session.provider is not self._provider
            or session.lock is not self._lock
            or session.mode != self._session_mode
            or session.snapshot is None
        ):
            self._raise_invalid(RECOVERY_AUTH_LIFECYCLE_LOST)
        try:
            current = self._provider.snapshot()
        except Exception:  # noqa: BLE001 - lost provider snapshot is fail-closed
            self._raise_invalid(RECOVERY_AUTH_LIFECYCLE_LOST)
        if current != self._snapshot:
            self._raise_invalid(RECOVERY_AUTH_GENERATION_CHANGED)
        return RecoveryAuthContext(
            mode=MODE_GENERATION,
            binding_id=self._binding_id,
            pid=self._pid,
            snapshot=self._snapshot,
        )

    def _resolve_legacy(self) -> RecoveryAuthContext:
        if not _legacy_session_valid_for_binding(self._session):
            self._raise_invalid(RECOVERY_AUTH_LIFECYCLE_LOST)
        return RecoveryAuthContext(
            mode=MODE_LEGACY_UNAVAILABLE,
            binding_id=self._binding_id,
            pid=self._pid,
            snapshot=None,
        )

    def resolve(self) -> RecoveryAuthContext:
        if self._closed:
            raise _fail(RECOVERY_AUTH_UNBOUND)
        if self._pid != os.getpid():
            raise _fail(RECOVERY_AUTH_PROCESS_CHANGED)
        if self._invalid_code is not None:
            raise _fail(self._invalid_code)
        self._validate_once()
        if self._closed:
            raise _fail(RECOVERY_AUTH_UNBOUND)
        if self._invalid_code is not None:
            raise _fail(self._invalid_code)
        if self._mode == MODE_GENERATION:
            context = self._resolve_generation()
        else:
            context = self._resolve_legacy()
        if self._closed:
            raise _fail(RECOVERY_AUTH_UNBOUND)
        return context


def _validate_generation_registration(session: Any) -> tuple[Any, Any]:
    from src.services.system_maintenance import MaintenanceController
    from src.services.system_recovery_bootstrap import (
        ApplicationBootstrapSession,
        ProcessLockHandle,
        RecoveryCapability,
    )
    from src.services.system_recovery_generation import SystemRecoveryGenerationProvider

    if not isinstance(session, ApplicationBootstrapSession):
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    if session.mode == "blocked":
        raise _fail(RECOVERY_AUTH_BLOCKED)
    if session.mode not in {"normal", "recovery_audit"}:
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    if session.state != recovery_types.INITIALIZED or not session.starts_business:
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    if session.audit_only is not (session.mode == "recovery_audit"):
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    capability = session.capability
    if (
        not isinstance(capability, RecoveryCapability)
        or capability.supported_platform is not True
        or capability.supported_filesystems is not True
        or capability.single_process_lock is not True
    ):
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    provider = session.provider
    lock = session.lock
    controller = session.controller
    snapshot = session.snapshot
    if (
        not isinstance(provider, SystemRecoveryGenerationProvider)
        or not isinstance(lock, ProcessLockHandle)
        or not isinstance(controller, MaintenanceController)
        or not _is_generation_snapshot(snapshot)
        or lock.closed
        or lock.pid != os.getpid()
    ):
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    try:
        provider_snapshot = provider.snapshot()
    except Exception as exc:  # noqa: BLE001 - unusable provider is invalid registration
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION) from exc
    if provider_snapshot != snapshot:
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    try:
        lock.verify()
    except Exception as exc:  # noqa: BLE001 - dead lock is invalid registration
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION) from exc
    return provider, lock


def register_recovery_auth_binding(
    session: "ApplicationBootstrapSession",
    *,
    validate_lifecycle: Callable[[], None],
    close_admission: Callable[[], None],
) -> RecoveryAuthBinding:
    """Register the real B session's verified generation/legacy runtime binding.

    The B-owned bridge must call this after startup (before token fixtures and
    requests) and call ``close()`` before releasing the provider/lifecycle lock.
    """
    from src.services.system_recovery_bootstrap import ApplicationBootstrapSession

    if not callable(validate_lifecycle) or not callable(close_admission):
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    if not isinstance(session, ApplicationBootstrapSession):
        raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
    if session.mode == "blocked":
        raise _fail(RECOVERY_AUTH_BLOCKED)

    if session.mode == "normal_unavailable":
        if not _is_legacy_unavailable_session(session):
            raise _fail(RECOVERY_AUTH_INVALID_REGISTRATION)
        mode = MODE_LEGACY_UNAVAILABLE
        snapshot = None
        provider = None
        lock = None
    else:
        provider, lock = _validate_generation_registration(session)
        mode = MODE_GENERATION
        snapshot = session.snapshot

    try:
        validate_lifecycle()
    except Exception as exc:  # noqa: BLE001 - lifecycle already lost
        raise _fail(RECOVERY_AUTH_LIFECYCLE_LOST) from exc

    binding = RecoveryAuthBinding(
        session=session,
        mode=mode,
        session_mode=session.mode,
        snapshot=snapshot,
        provider=provider,
        lock=lock,
        validate_lifecycle=validate_lifecycle,
        close_admission=close_admission,
    )
    with _registry_lock:
        _bindings.append(binding)
    return binding


def current_recovery_auth_context() -> RecoveryAuthContext:
    with _registry_lock:
        if not _bindings:
            raise _fail(RECOVERY_AUTH_UNBOUND)
        binding = _bindings[-1]
    return binding.resolve()


def require_recovery_auth_context(context: object) -> RecoveryAuthContext:
    if not isinstance(context, RecoveryAuthContext):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    current = current_recovery_auth_context()
    if current != context:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    return current


def attach_recovery_generation_claim(
    payload: Mapping[str, Any],
    *,
    expected_context: RecoveryAuthContext | None = None,
) -> dict[str, Any]:
    """Return a copied token payload with the server generation claim in verified mode."""
    context = require_recovery_auth_context(expected_context) if expected_context is not None else None
    if not isinstance(payload, Mapping) or RECOVERY_GENERATION_CLAIM in payload:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if context is None:
        context = current_recovery_auth_context()
    if context.mode == MODE_LEGACY_UNAVAILABLE:
        return dict(payload)
    if context.mode != MODE_GENERATION or context.snapshot is None:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    attached = dict(payload)
    attached[RECOVERY_GENERATION_CLAIM] = context.snapshot.generation
    return attached


def verify_recovery_generation_claim(
    payload: Mapping[str, Any],
    *,
    expected_context: RecoveryAuthContext | None = None,
) -> RecoveryAuthContext:
    """Strictly verify the server generation claim against the current binding."""
    context = require_recovery_auth_context(expected_context) if expected_context is not None else None
    if not isinstance(payload, Mapping):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if context is None:
        context = current_recovery_auth_context()
    if context.mode == MODE_LEGACY_UNAVAILABLE:
        if RECOVERY_GENERATION_CLAIM in payload:
            raise _fail(RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH)
        return context
    if context.mode != MODE_GENERATION or context.snapshot is None:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if RECOVERY_GENERATION_CLAIM not in payload:
        raise _fail(RECOVERY_AUTH_TOKEN_CLAIM_MISSING)
    claim = payload[RECOVERY_GENERATION_CLAIM]
    if not isinstance(claim, str) or claim != context.snapshot.generation:
        raise _fail(RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH)
    return context


# --- target admin proof and account invariant ---------------------------


def _verify_password(password: str, hashed: str | None) -> bool:
    from src.services.auth_service import verify_password

    return verify_password(password, hashed)


def _has_usable_hash(hashed: str | None) -> bool:
    from src.services.auth_service import has_usable_password_hash

    return has_usable_password_hash(hashed)


def _require_candidate_connection(connection: object) -> sqlite3.Connection:
    if not isinstance(connection, sqlite3.Connection):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    try:
        rows = connection.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error as exc:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT) from exc
    names = [row[1] for row in rows]
    if len(names) != 1 or names[0] != "main":
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    return connection


def _require_source_context(source: object, runtime: RecoveryAuthContext) -> TargetProofSourceContext:
    if not isinstance(source, TargetProofSourceContext) or runtime.snapshot is None:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if runtime.mode != MODE_GENERATION or not _is_generation_snapshot(runtime.snapshot):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    actor = source.actor
    expected = source.expected_generation
    if not isinstance(actor, recovery_types.RecoveryActor) or not _is_generation_snapshot(expected):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if (
        not _is_real_int(actor.user_id)
        or actor.user_id <= 0
        or not isinstance(actor.username, str)
        or not actor.username.strip()
        or not _is_real_int(actor.auth_version)
        or actor.auth_version < 0
        or not _is_hex(actor.generation, recovery_types.MAX_HEX_DIGEST)
    ):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if expected != runtime.snapshot or actor.generation != expected.generation:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if (
        source.target_kind not in recovery_types.TARGET_KINDS
        or not _is_hex(source.target_id, recovery_types.MAX_HEX_ID)
        or not _is_hex(source.expected_manifest_sha256, recovery_types.MAX_HEX_DIGEST)
        or not isinstance(source.reserved_admin_username, str)
        or not source.reserved_admin_username.strip()
    ):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    return source


def _validate_proof_inputs(username: object, password: object) -> tuple[str, str]:
    if not isinstance(username, str) or not isinstance(password, str):
        raise _fail(RECOVERY_AUTH_PROOF_INPUT_INVALID)
    stripped = username.strip()
    if not stripped or not password:
        raise _fail(RECOVERY_AUTH_PROOF_INPUT_INVALID)
    try:
        encoded = password.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise _fail(RECOVERY_AUTH_PROOF_INPUT_INVALID) from exc
    if len(encoded) > recovery_types.PROOF_MAX_PASSWORD_BYTES:
        raise _fail(RECOVERY_AUTH_PROOF_INPUT_INVALID)
    return stripped, password


def _lookup_proof_row(connection: sqlite3.Connection, username: str, reserved_admin_username: str) -> Any:
    row = connection.execute(
        f'SELECT {_PROOF_COLUMNS} FROM "user" WHERE username = ? LIMIT 1',
        (username,),
    ).fetchone()
    if row is not None:
        return row
    if username == reserved_admin_username.strip():
        return connection.execute(
            f'SELECT {_PROOF_COLUMNS} FROM "user" WHERE TRIM(username) = ? ORDER BY id LIMIT 1',
            (username,),
        ).fetchone()
    return None


def _is_admin_flag(value: object) -> bool:
    return value in (1, True)


def _proof_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def verify_target_admin_proof(
    connection: sqlite3.Connection,
    *,
    username: object,
    password: object,
    context: TargetProofSourceContext,
    control: "SystemRecoveryControl",
) -> recovery_types.TargetAdminProof:
    """Verify the selected backup-era admin password under A's atomic proof budget."""
    from src.services.system_recovery_control import SystemRecoveryControl

    runtime = current_recovery_auth_context()
    if runtime.mode != MODE_GENERATION:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    source = _require_source_context(context, runtime)
    if not isinstance(control, SystemRecoveryControl):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    candidate = _require_candidate_connection(connection)
    stripped, checked_password = _validate_proof_inputs(username, password)

    reservation = control.reserve_proof_attempt(source.actor.user_id)
    try:
        row = _lookup_proof_row(candidate, stripped, source.reserved_admin_username)
    except sqlite3.Error as exc:
        # Interrupted/unreadable verification keeps the reservation conservatively counted.
        raise RecoveryAuthError(
            RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED,
            _DETAILS[RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED],
        ) from exc

    verified = False
    if row is not None:
        hashed = row[2]
        if _is_admin_flag(row[3]) and _has_usable_hash(hashed):
            verified = bool(_verify_password(checked_password, hashed))

    if not verified:
        control.complete_proof_failure(reservation.reservation_id, actor_user_id=source.actor.user_id)
        raise _fail(RECOVERY_AUTH_PROOF_DENIED)

    proof = recovery_types.TargetAdminProof(
        target_user_id=int(row[0]),
        target_username=str(row[1]),
        verified_at=_proof_timestamp(),
    )
    control.release_proof_reservation(reservation.reservation_id, actor_user_id=source.actor.user_id)
    return proof


def _fetch_account_row(connection: sqlite3.Connection, user_id: int) -> tuple[Any, ...] | None:
    try:
        return connection.execute(f'SELECT {_ADMIN_COLUMNS} FROM "user" WHERE id = ?', (user_id,)).fetchone()
    except sqlite3.Error as exc:
        raise _fail(RECOVERY_AUTH_READINESS_FAILED) from exc


def _require_usable_admin_row(connection: sqlite3.Connection, user_id: int, username: str) -> tuple[Any, ...]:
    row = _fetch_account_row(connection, user_id)
    if row is None or row[1] != username or not _is_admin_flag(row[3]) or not _has_usable_hash(row[2]):
        raise _fail(RECOVERY_AUTH_READINESS_FAILED)
    return row


def _account_digest_from_row(row: tuple[Any, ...]) -> str:
    user_id = row[0]
    username = row[1]
    hashed_password = row[2]
    auth_version = row[4]
    if (
        not _is_real_int(user_id)
        or user_id <= 0
        or not isinstance(username, str)
        or not isinstance(hashed_password, str)
        or not _is_real_int(auth_version)
        or auth_version < 0
    ):
        raise _fail(RECOVERY_AUTH_READINESS_FAILED)
    payload = {
        "id": user_id,
        "username": username,
        "hashed_password": hashed_password,
        "is_admin": bool(_is_admin_flag(row[3])),
        "auth_version": auth_version,
        "created_at": "" if row[5] is None else str(row[5]),
    }
    return hashlib.sha256(recovery_types.canonical_bytes(payload)).hexdigest()


def compute_admin_account_digest(connection: sqlite3.Connection, *, user_id: int, username: str) -> str:
    """Read-only semantic digest of the activated admin row (no secret returned)."""
    candidate = _require_candidate_connection(connection)
    if not _is_real_int(user_id) or user_id <= 0 or not isinstance(username, str) or not username:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    row = _require_usable_admin_row(candidate, user_id, username)
    return _account_digest_from_row(row)


def _validate_expectation(expectation: object) -> ActivatedAdminExpectation:
    if not isinstance(expectation, ActivatedAdminExpectation):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if (
        expectation.direction not in _ALLOWED_DIRECTIONS
        or not _is_hex(expectation.request_id, recovery_types.MAX_HEX_ID)
        or not _is_hex(expectation.plan_id, recovery_types.MAX_HEX_ID)
        or not _is_hex(expectation.plan_sha256, recovery_types.MAX_HEX_DIGEST)
        or not _is_hex(expectation.binding_digest, recovery_types.MAX_HEX_DIGEST)
        or not _is_real_int(expectation.principal_user_id)
        or expectation.principal_user_id <= 0
        or not isinstance(expectation.principal_username, str)
        or not expectation.principal_username
        or not _is_hex(expectation.account_digest, recovery_types.MAX_HEX_DIGEST)
    ):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    proof = expectation.target_proof
    if expectation.direction == "target":
        if (
            not isinstance(proof, recovery_types.TargetAdminProof)
            or not _is_real_int(proof.target_user_id)
            or proof.target_user_id != expectation.principal_user_id
            or not isinstance(proof.target_username, str)
            or proof.target_username != expectation.principal_username
            or not isinstance(proof.verified_at, str)
            or not proof.verified_at
        ):
            raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    elif proof is not None:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    return expectation


def _call_lifecycle_validator(callback: Callable[[], None] | None) -> None:
    if callback is None:
        return
    try:
        callback()
    except Exception as exc:  # noqa: BLE001 - lost lifecycle fails closed
        raise _fail(RECOVERY_AUTH_LIFECYCLE_LOST) from exc


def verify_activated_admin_readiness(
    connection: sqlite3.Connection,
    expectation: ActivatedAdminExpectation,
    *,
    verified_generation: recovery_types.GenerationSnapshot,
    validate_lifecycle: Callable[[], None] | None = None,
) -> ActivatedAdminReadiness:
    """Verify the activated direction's admin principal against fixed plan bindings."""
    checked = _validate_expectation(expectation)
    if not _is_generation_snapshot(verified_generation):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    if validate_lifecycle is not None and not callable(validate_lifecycle):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    candidate = _require_candidate_connection(connection)
    _call_lifecycle_validator(validate_lifecycle)
    row = _require_usable_admin_row(candidate, checked.principal_user_id, checked.principal_username)
    digest = _account_digest_from_row(row)
    if digest != checked.account_digest:
        raise _fail(RECOVERY_AUTH_READINESS_FAILED)
    _call_lifecycle_validator(validate_lifecycle)
    return ActivatedAdminReadiness(
        direction=checked.direction,
        request_id=checked.request_id,
        plan_id=checked.plan_id,
        plan_sha256=checked.plan_sha256,
        binding_digest=checked.binding_digest,
        principal_user_id=checked.principal_user_id,
        principal_username=checked.principal_username,
        account_digest=checked.account_digest,
        generation=verified_generation.generation,
        counter=verified_generation.counter,
    )


# --- activation security transform (inside caller's C transaction) -------


def _require_sqlite_connection(connection: object) -> sqlite3.Connection:
    if not isinstance(connection, sqlite3.Connection):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    try:
        connection.execute("SELECT 1").fetchone()
    except sqlite3.Error as exc:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT) from exc
    return connection


def _unrevoked_agent_count(connection: sqlite3.Connection) -> int:
    try:
        row = connection.execute(
            "SELECT COUNT(*) FROM agent_credential WHERE revoked IS NULL OR revoked != 1"
        ).fetchone()
    except sqlite3.Error as exc:
        raise _fail(RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED) from exc
    return int(row[0])


def soft_revoke_agent_credentials(connection: sqlite3.Connection) -> None:
    """Set every Agent credential revoked inside the caller's existing transaction.

    Exact contract: accepts an open ``sqlite3.Connection`` already in a caller
    transaction; never commits, rolls back, opens another connection or changes
    rows other than ``agent_credential.revoked``. Verification happens before
    return; the caller must verify again before its single activation commit.
    """
    if not isinstance(connection, sqlite3.Connection):
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT)
    try:
        connection.execute("SELECT 1").fetchone()
    except sqlite3.Error as exc:
        raise _fail(RECOVERY_AUTH_INVALID_CONTEXT) from exc
    if connection.in_transaction is not True:
        raise _fail(RECOVERY_AUTH_TRANSACTION_REQUIRED)
    try:
        connection.execute("UPDATE agent_credential SET revoked = 1 WHERE revoked IS NULL OR revoked != 1")
    except sqlite3.Error as exc:
        raise _fail(RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED) from exc
    if _unrevoked_agent_count(connection) != 0:
        raise _fail(RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED)


def count_unrevoked_agent_credentials(connection: sqlite3.Connection) -> int:
    """Read-only count of Agent credentials not soft-revoked."""
    candidate = _require_sqlite_connection(connection)
    return _unrevoked_agent_count(candidate)


def verify_agent_credentials_revoked(connection: sqlite3.Connection) -> None:
    """Fail closed unless every Agent credential is revoked in the visible state."""
    candidate = _require_sqlite_connection(connection)
    if _unrevoked_agent_count(candidate) != 0:
        raise _fail(RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED)
