"""C8 B-final slice 2: startup recovery callbacks, readiness adapter and boot identity."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.config import AppConfig
from src.services import system_recovery_bootstrap as bootstrap
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_auth import (
    RecoveryAuthError,
    compute_admin_account_digest,
    soft_revoke_agent_credentials,
)
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_protection import read_request_protection_metadata
from src.services.system_recovery_service import (
    RecoveryReadinessContext,
    RecoveryReadinessProof,
    RecoverySecurityCallbacks,
    resume_incomplete_recovery,
)
from src.services.system_recovery_storage import build_layout

logger = logging.getLogger("src.services.system_recovery_startup")

_DIRECTION_BY_PHASE = {"aborted_before_switch": "pre_fence_abort", "rolled_back": "rollback"}


class StartupRecoveryRefused(RuntimeError):
    """A startup recovery precondition failed; the code is closed and carries no data."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass
class _ResumeState:
    request_id: str | None = None


def reason_of(exc: BaseException) -> str:
    cause = exc.__cause__
    while cause is not None:
        # The rollback wraps a readiness refusal as a storage error; log the real reason.
        if isinstance(cause, StartupRecoveryRefused):
            return cause.reason_code
        cause = cause.__cause__
    for attribute in ("code", "reason_code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, str) and value:
            return value
    return type(exc).__name__


def _unfinished_requests(config: AppConfig) -> tuple[Any, ...]:
    control = SystemRecoveryControl(config)
    try:
        page = control.list_requests(limit=recovery_types.MAX_PROJECTION_PAGE)
    finally:
        control.close()
    return tuple(item for item in page.items if item.phase not in recovery_types.TERMINAL_PHASES)


def _open_read_only(path: Path) -> sqlite3.Connection:
    try:
        return sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise StartupRecoveryRefused("database_unreadable") from exc


def account_digest(path: Path, user_id: int, username: str) -> str:
    connection = _open_read_only(path)
    try:
        return compute_admin_account_digest(connection, user_id=user_id, username=username)
    except (sqlite3.Error, RecoveryAuthError) as exc:
        raise StartupRecoveryRefused("readiness_failed") from exc
    finally:
        connection.close()


def _live_auth_version(path: Path, user_id: int) -> int:
    connection = _open_read_only(path)
    try:
        row = connection.execute('SELECT auth_version FROM "user" WHERE id = ?', (user_id,)).fetchone()
    except sqlite3.Error as exc:
        raise StartupRecoveryRefused("readiness_failed") from exc
    finally:
        connection.close()
    if row is None or type(row[0]) is not int:
        raise StartupRecoveryRefused("readiness_failed")
    return int(row[0])


def rollback_readiness(config: AppConfig, context: RecoveryReadinessContext) -> RecoveryReadinessProof:
    """Rollback-only readiness adapter: compare the live admin with its protection."""
    if context.direction != "rollback":
        raise StartupRecoveryRefused("direction_refused")
    admin = context.previous_admin
    if not isinstance(admin, recovery_types.RecoveryActor) or context.proof_metadata is not None:
        raise StartupRecoveryRefused("previous_admin_missing")
    try:
        # The resume has already verified every byte of this protection in this process.
        protection_id, manifest_sha256, _manifest, _snapshot = read_request_protection_metadata(
            config, context.request_id
        )
    except SystemRecoveryError as exc:
        raise StartupRecoveryRefused(reason_of(exc)) from exc
    if manifest_sha256 != context.source_identity:
        raise StartupRecoveryRefused("protection_mismatch")
    protection_db = build_layout(config).db.artifact_path("protection", protection_id)
    live_db = Path(context.database_path)
    live_digest = account_digest(live_db, admin.user_id, admin.username)
    protection_digest = account_digest(protection_db, admin.user_id, admin.username)
    if (
        # Equal digests include equal auth versions.
        live_digest != protection_digest or _live_auth_version(live_db, admin.user_id) != admin.auth_version
    ):
        raise StartupRecoveryRefused("account_mismatch")
    return RecoveryReadinessProof(
        direction=context.direction,
        verified=True,
        binding_digest=context.binding_digest,
        state_digest=context.state_digest,
        principal_user_id=admin.user_id,
    )


def _security_callbacks(config: AppConfig) -> RecoverySecurityCallbacks:
    return RecoverySecurityCallbacks(
        soft_revoke_agent_credentials=soft_revoke_agent_credentials,
        verify_admin_readiness=lambda context: rollback_readiness(config, context),
    )


class _StartupStorage:
    """Storage part: resume the interrupted request with D's security hooks."""

    def __init__(self, state: _ResumeState) -> None:
        self._state = state

    def resume_startup(self, context: bootstrap.StartupRecoveryContext) -> bootstrap.RecoveryResumeOutcome:
        config = context.config
        try:
            unfinished = _unfinished_requests(config)
            active_missing = (
                context.inspection.state == recovery_types.BLOCKED_ACTIVE_MISSING or not Path(config.db_path).is_file()
            )
            if active_missing and (
                len(unfinished) != 1 or unfinished[0].phase not in recovery_types.ROLLBACK_ALLOWED_PHASES
            ):
                raise StartupRecoveryRefused("active_missing_before_fence")
            if active_missing and not (
                build_layout(config).db.artifact_path("old", unfinished[0].request_id).is_file()
            ):
                # Nothing can be put back; starting a rollback would only spend one of two attempts.
                raise StartupRecoveryRefused("active_missing_not_parked")
            if len(unfinished) == 1:
                self._state.request_id = unfinished[0].request_id
            return resume_incomplete_recovery(context, callbacks=_security_callbacks(config))
        except Exception as exc:
            logger.warning("startup recovery storage callback failed: %s", reason_of(exc))
            raise


class _StartupAuth:
    """Auth part: the resumed request ended and its administrator still logs in."""

    def __init__(self, state: _ResumeState) -> None:
        self._state = state

    def verify_readiness(self, context: bootstrap.StartupRecoveryContext) -> bootstrap.RecoveryResumeOutcome:
        config = context.config
        try:
            request_id = self._state.request_id
            if request_id is None:
                raise StartupRecoveryRefused("request_unknown")
            control = SystemRecoveryControl(config)
            try:
                view = control.get_request(request_id)
            finally:
                control.close()
            if view.phase not in _DIRECTION_BY_PHASE:
                raise StartupRecoveryRefused("request_phase_refused")
            live_db = Path(config.db_path)
            if not live_db.is_file():
                raise StartupRecoveryRefused("active_missing")
            account_digest(live_db, view.actor_user_id, view.actor_username)
        except Exception as exc:
            logger.warning("startup recovery auth callback failed: %s", reason_of(exc))
            raise
        return bootstrap.RecoveryResumeOutcome(
            completed=True,
            quiescent=True,
            direction=_DIRECTION_BY_PHASE[view.phase],
            detail_code=view.phase,
        )


def startup_callbacks() -> bootstrap.RecoveryStartupCallbacks:
    """Build the storage and auth callbacks used by a normal application start."""
    state = _ResumeState()
    return bootstrap.RecoveryStartupCallbacks(storage=_StartupStorage(state), auth=_StartupAuth(state))
