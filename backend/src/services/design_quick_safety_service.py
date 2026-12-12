"""C6 H2 safety budgets: constant-size ledger reads, exact admission and administrative publication.

Limits and usage live in the H1 singleton; this module adds no table, column or migration. Every
decision uses exact integers. ``valid=False`` means the ledger is missing or damaged and no
number from it is trusted; the caller must pause instead of guessing.
"""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass
from datetime import datetime

from fastapi import Response
from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from src.models.design_quick import (
    QUICK_ACCOUNTING_MAX,
    DesignQuickSafetyState,
    DesignQuickStatus,
)
from src.models.project import Project
from src.models.user import User
from src.schemas.design_quick_history import QuickHistorySafetyUpdate
from src.services.design_baseline_access_service import AdminArchiveScope, begin_snapshot
from src.services.design_snapshot_service import SnapshotError

logger = logging.getLogger(__name__)

MIN_FREE_BYTES = 1 << 30
SCHEDULED_LIMIT = "scheduled_limit"
PROTECTION_LIMIT = "protection_limit"
PROTECTION_RESERVE = "protection_reserve"
STORAGE_FLOOR = "storage_floor"
STORAGE_UNAVAILABLE = "storage_unavailable"
UNCONFIGURED = "unconfigured"
UNAVAILABLE = "accounting_unavailable"
# Rejection reasons shared with the capture unit; persisted reason codes stay distinct.
ACCOUNTING_UNAVAILABLE = UNAVAILABLE
SAFETY_UNCONFIGURED = "safety_unconfigured"
SAFETY_SCHEDULED_LIMIT = "safety_scheduled_limit"
SAFETY_PROTECTION_RESERVE = "safety_protection_reserve"
QUOTA_REASONS = {SCHEDULED_LIMIT: SAFETY_SCHEDULED_LIMIT, PROTECTION_RESERVE: SAFETY_PROTECTION_RESERVE}
_PAUSE_PREFIXES = (SAFETY_SCHEDULED_LIMIT, SAFETY_PROTECTION_RESERVE)


@dataclass(frozen=True)
class SafetyState:
    """One constant-size read of the singleton; ``valid`` gates every number below."""

    valid: bool
    scheduled_limit: int | None = None
    protection_limit: int | None = None
    scheduled_stored_bytes: int = 0
    protection_stored_bytes: int = 0
    scheduled_snapshot_count: int = 0
    protection_snapshot_count: int = 0

    @property
    def configured(self) -> bool:
        return self.valid and self.scheduled_limit is not None

    @property
    def headroom(self) -> tuple[int | None, int | None]:
        if not self.configured:
            return None, None
        assert self.scheduled_limit is not None and self.protection_limit is not None
        return (
            max(self.scheduled_limit - self.scheduled_stored_bytes, 0),
            max(self.protection_limit - self.protection_stored_bytes, 0),
        )


def database_free_bytes(session: Session) -> int:
    """Free bytes on the SQLite file's volume; an unknown location is a storage failure."""
    database = session.get_bind().url.database
    if not database or database == ":memory:":
        raise OSError("quick history requires a file-backed SQLite database")
    return shutil.disk_usage(os.path.dirname(os.path.abspath(database))).free


def _valid_count(value: object) -> bool:
    return type(value) is int and 0 <= value <= QUICK_ACCOUNTING_MAX


def _valid_limits(limits: tuple[object, object]) -> bool:
    if limits == (None, None):
        return True
    return all(type(value) is int and 1 <= value <= QUICK_ACCOUNTING_MAX for value in limits)


def read_safety_state(session: Session) -> SafetyState:
    """Missing/damaged ledger is ``valid=False``; no partial number is ever returned as valid."""
    table = DesignQuickSafetyState.__table__
    try:
        row = session.execute(
            select(
                table.c.scheduled_limit_bytes,
                table.c.protection_limit_bytes,
                table.c.scheduled_stored_bytes,
                table.c.protection_stored_bytes,
                table.c.scheduled_snapshot_count,
                table.c.protection_snapshot_count,
            ).where(table.c.id == 1)
        ).one_or_none()
    except SQLAlchemyError:
        return SafetyState(valid=False)
    if row is None:
        return SafetyState(valid=False)
    limits = (row[0], row[1])
    counts = row[2:]
    if not _valid_limits(limits) or not all(_valid_count(value) for value in counts):
        return SafetyState(valid=False)
    return SafetyState(True, *limits, *counts)


def scheduled_refusal(state: SafetyState, stored_bytes: int, free_bytes: int) -> str | None:
    """The exact scheduled insertion decision; equality passes and one byte short refuses."""
    if not state.valid:
        return UNAVAILABLE
    if not state.configured:
        return UNCONFIGURED
    assert state.scheduled_limit is not None and state.protection_limit is not None
    payload = stored_bytes
    # An ordinary physical-floor shortage is a storage failure, never a quota pause.
    if free_bytes < MIN_FREE_BYTES + 2 * payload:
        return STORAGE_FLOOR
    if state.scheduled_stored_bytes + payload > state.scheduled_limit:
        return SCHEDULED_LIMIT
    reserve = max(state.protection_limit - state.protection_stored_bytes, 0)
    if free_bytes < MIN_FREE_BYTES + 2 * payload + 2 * reserve:
        return PROTECTION_RESERVE
    return None


def protection_refusal(state: SafetyState, stored_bytes: int, free_bytes: int) -> str | None:
    """The exact protection (new repair) decision; equality passes."""
    if not state.valid:
        return UNAVAILABLE
    if not state.configured:
        return UNCONFIGURED
    assert state.protection_limit is not None
    if state.protection_stored_bytes + stored_bytes > state.protection_limit:
        return PROTECTION_LIMIT
    if free_bytes < MIN_FREE_BYTES + 2 * stored_bytes:
        return STORAGE_FLOOR
    return None


def _unconfigured() -> SnapshotError:
    return SnapshotError(
        "快速历史安全预算尚未配置，暂不能预览或执行恢复；请管理员先配置预算", "QUICK_SAFETY_UNCONFIGURED", 409
    )


def _unavailable() -> SnapshotError:
    return SnapshotError(
        "快速历史用量核算不可用，不能执行本次操作，也未做任何修改", "QUICK_SAFETY_ACCOUNTING_UNAVAILABLE", 409
    )


def require_configured(session: Session) -> SafetyState:
    """New restore preview/apply refuse NULL or damaged accounting before expensive work."""
    state = read_safety_state(session)
    if not state.valid:
        raise _unavailable()
    if not state.configured:
        raise _unconfigured()
    return state


def _utc(value: datetime | None) -> str | None:
    return value.isoformat(timespec="microseconds") + "Z" if value is not None else None


def _paused_summary(session: Session) -> dict[str, object]:
    """Aggregate only project-status metadata for active, owned projects; no payload reads."""
    counts: dict[str, int] = {}
    latest: datetime | None = None
    for prefix in _PAUSE_PREFIXES:
        statement = (
            select(func.count(), func.max(DesignQuickStatus.checked_at))
            .select_from(DesignQuickStatus)
            .join(Project, Project.id == DesignQuickStatus.project_id)
            .outerjoin(User, User.id == Project.owner_id)
            .where(
                Project.deleted_at.is_(None),
                User.id.is_not(None),
                DesignQuickStatus.capture_status.is_(None),
                DesignQuickStatus.cleanup_reason.startswith(prefix),
            )
        )
        count, observed = session.execute(statement).one()
        counts[prefix] = int(count or 0)
        if observed is not None and (latest is None or observed > latest):
            latest = observed
    return {
        "scheduled_limit_count": counts[SAFETY_SCHEDULED_LIMIT],
        "protection_reserve_count": counts[SAFETY_PROTECTION_RESERVE],
        "latest_checked_at": _utc(latest),
    }


def _free_sample(session: Session) -> int | None:
    try:
        return database_free_bytes(session)
    except OSError:
        return None


def _admissions(state: SafetyState, free_bytes: int | None, observed: dict[str, object]) -> tuple[str, str]:
    """Advisory labels only: a zero-payload floor check never admits a positive payload."""
    if not state.configured:
        return UNCONFIGURED, UNCONFIGURED
    assert state.scheduled_limit is not None and state.protection_limit is not None
    capture, restore = "advisory_ready", "advisory_ready"
    if state.protection_stored_bytes >= state.protection_limit:
        restore = PROTECTION_LIMIT
    # Exhausted protection leaves an unused reserve of exactly zero, which never blocks capture.
    reserve = max(state.protection_limit - state.protection_stored_bytes, 0)
    if state.scheduled_stored_bytes >= state.scheduled_limit:
        capture = SCHEDULED_LIMIT
    elif reserve > 0 and free_bytes is not None and MIN_FREE_BYTES <= free_bytes < MIN_FREE_BYTES + 2 * reserve:
        capture = PROTECTION_RESERVE
    if capture == "advisory_ready" or restore == "advisory_ready":
        if free_bytes is None:
            capture = "storage_unavailable" if capture == "advisory_ready" else capture
            restore = "storage_unavailable" if restore == "advisory_ready" else restore
        elif free_bytes < MIN_FREE_BYTES:
            capture = STORAGE_FLOOR if capture == "advisory_ready" else capture
            restore = STORAGE_FLOOR if restore == "advisory_ready" else restore
    if capture == "advisory_ready":
        if observed["scheduled_limit_count"]:
            capture = "observed_scheduled_limit"
        elif observed["protection_reserve_count"]:
            capture = "observed_protection_reserve"
    return capture, restore


def _view(state: SafetyState, session: Session) -> dict[str, object]:
    """The closed response object shared by GET and a successful PUT."""
    if not state.valid:
        return {
            "accounting_state": "unavailable",
            "configured": None,
            "scheduled_limit_bytes": None,
            "protection_limit_bytes": None,
            "scheduled_stored_bytes": None,
            "protection_stored_bytes": None,
            "scheduled_snapshot_count": None,
            "protection_snapshot_count": None,
            "scheduled_headroom_bytes": None,
            "protection_headroom_bytes": None,
            "capture_admission": UNAVAILABLE,
            "restore_admission": UNAVAILABLE,
            "observed_capture_pauses": None,
        }
    observed = _paused_summary(session)
    capture, restore = _admissions(state, _free_sample(session), observed)
    scheduled_headroom, protection_headroom = state.headroom
    return {
        "accounting_state": "valid",
        "configured": state.configured,
        "scheduled_limit_bytes": state.scheduled_limit,
        "protection_limit_bytes": state.protection_limit,
        "scheduled_stored_bytes": state.scheduled_stored_bytes,
        "protection_stored_bytes": state.protection_stored_bytes,
        "scheduled_snapshot_count": state.scheduled_snapshot_count,
        "protection_snapshot_count": state.protection_snapshot_count,
        "scheduled_headroom_bytes": scheduled_headroom,
        "protection_headroom_bytes": protection_headroom,
        "capture_admission": capture,
        "restore_admission": restore,
        "observed_capture_pauses": observed,
    }


def safety_view(scope: AdminArchiveScope, *, response: Response | None = None) -> dict[str, object]:
    """The closed global view; an unavailable ledger exposes no partial numbers."""
    scope.authorize(response=response)
    return _view(read_safety_state(scope.session), scope.session)


def _busy() -> SnapshotError:
    return SnapshotError("安全预算正在被其他管理员保存，请稍后重新读取后再保存", "QUICK_SAFETY_BUSY", 409)


def _confirmation_required() -> SnapshotError:
    return SnapshotError(
        "提交的预算低于当前用量；确认会让自动快照与恢复暂停，请重新读取后显式确认",
        "QUICK_SAFETY_CONFIRMATION_REQUIRED",
        409,
    )


def _unconfirmed() -> SnapshotError:
    return SnapshotError(
        "安全预算保存结果未确认；请手动重新读取核对，不要自动重试", "QUICK_SAFETY_SAVE_UNCONFIRMED", 500
    )


def _begin_writer(session: Session) -> None:
    # Imported locally: the capture/reader modules import this module for admission helpers.
    from src.services.design_quick_capture_service import is_sqlite_busy

    try:
        begin_snapshot(session, write=True)
        return
    except DBAPIError as exc:
        if not is_sqlite_busy(exc):
            logger.error("Quick safety writer begin failed exception=%s", type(exc).__name__)
            raise
        session.rollback()
        raise _busy() from None


def save_safety(
    scope: AdminArchiveScope, data: QuickHistorySafetyUpdate, *, response: Response | None = None
) -> dict[str, object]:
    """One fresh physical writer owns reauthorization, comparison, UPDATE and COMMIT."""
    session = scope.session
    _begin_writer(session)
    try:
        scope.authorize(response=response)
        state = read_safety_state(session)
        if not state.valid:
            raise _unavailable()
        below_usage = (
            data.scheduled_limit_bytes < state.scheduled_stored_bytes
            or data.protection_limit_bytes < state.protection_stored_bytes
        )
        if below_usage and data.confirm_over_usage_pause is not True:
            raise _confirmation_required()
        session.execute(
            update(DesignQuickSafetyState.__table__)
            .where(DesignQuickSafetyState.__table__.c.id == 1)
            .values(
                scheduled_limit_bytes=data.scheduled_limit_bytes,
                protection_limit_bytes=data.protection_limit_bytes,
            )
        )
        committed = SafetyState(
            True,
            data.scheduled_limit_bytes,
            data.protection_limit_bytes,
            state.scheduled_stored_bytes,
            state.protection_stored_bytes,
            state.scheduled_snapshot_count,
            state.protection_snapshot_count,
        )
        result = _view(committed, session)
    except SnapshotError:
        if session.in_transaction():
            session.rollback()
        raise
    except HTTPException:
        if session.in_transaction():
            session.rollback()
        raise
    except Exception as exc:
        if session.in_transaction():
            session.rollback()
        logger.error("Quick safety save failed before commit exception=%s", type(exc).__name__)
        raise _unconfirmed() from None
    try:
        session.commit()
    except Exception as exc:
        logger.error("Quick safety save unconfirmed exception=%s", type(exc).__name__)
        raise _unconfirmed() from None
    logger.info(
        "Quick safety saved scheduled_limit=%s protection_limit=%s actor_user_id=%s",
        data.scheduled_limit_bytes,
        data.protection_limit_bytes,
        scope.user_id,
    )
    return result
