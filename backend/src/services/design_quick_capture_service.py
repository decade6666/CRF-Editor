"""Automatic per-project quick capture and retention unit (C6 S2a).

One unit holds the project's shared history lease and the process heavy slot,
reads one coherent snapshot, captures and encodes outside any writer, then
publishes, cleans and records status in a single BEGIN IMMEDIATE writer. It
never renders, touches files or Agent state, changes design revisions, or logs
design content. Loop, round and lifespan wiring belong to S2b.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from src.config import QuickHistoryPolicy
from src.models.design_quick import DesignQuickSnapshot, DesignQuickStatus
from src.models.project import Project
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_baseline_state_service import c6_heavy_slot, project_history_access
from src.services.design_quick_codec import EncodedQuickDesign, decode_quick_design, encode_quick_design
from src.services.design_quick_reader import (
    active_pin_ids,
    decode_stored_quick_design,
    project_lifecycle,
    project_lifecycle_query,
    retention_rows,
)
from src.services.design_quick_retention import age_cutoff, plan_quick_retention
from src.services.design_quick_safety_service import (
    ACCOUNTING_UNAVAILABLE,
    MIN_FREE_BYTES,
    QUOTA_REASONS,
    SAFETY_UNCONFIGURED,
    STORAGE_FLOOR,
    SafetyState,
    read_safety_state,
    scheduled_refusal,
)
from src.services.design_quick_storage_service import delete_quick_snapshots, insert_quick_snapshot
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import SnapshotError, capture_project_design

# Re-exported for existing callers/tests; noqa keeps the alias explicit.
__all__ = ["MIN_FREE_BYTES"]

logger = logging.getLogger(__name__)

UNIT_DEADLINE_SECONDS = 30.0
AUTOMATIC_LABEL = "自动快照"
_CACHED_FAILURES = {"SNAPSHOT_LIMIT_EXCEEDED": "failed_limit", "SNAPSHOT_INVALID": "failed_invalid"}
_BUSY_MARKERS = ("database is locked", "database table is locked")
_STORAGE_MARKERS = ("database or disk is full", "disk i/o error")
_QUIET_OUTCOMES = frozenset({"unchanged", "checked", "skipped_recycled", "skipped_unowned"})
_QUIET_PAUSE_REASONS = frozenset({"safety_unconfigured", "safety_scheduled_limit", "safety_protection_reserve"})
_ANY = object()


@dataclass(frozen=True)
class QuickUnitResult:
    """Round/log outcome; ``persisted`` tells whether the status row recorded it."""

    project_id: int
    capture_status: str | None = None
    cleanup_status: str | None = None
    cleanup_reason: str | None = None
    captured_seq: int | None = None
    deleted_rows: int = 0
    deleted_bytes: int = 0
    persisted: bool = False
    absent: bool = False
    stopped: bool = False


@dataclass(frozen=True)
class _Latest:
    """Only identity and verified hashes survive verification (D13)."""

    id: str
    capture_seq: int
    source_revision: str
    restorable_hash: str
    valid: bool


@dataclass(frozen=True)
class _Observed:
    owner_id: int | None
    revision: str
    latest: _Latest | None
    last_checked_revision: str | None
    last_capture_seq: int
    failed_revision: str | None
    capture_status: str | None

    @property
    def latest_identity(self) -> tuple[str, int] | None:
        return (self.latest.id, self.latest.capture_seq) if self.latest is not None else None

    @property
    def decision(self) -> str:
        """D4: the high-water clause stops a stale short-circuit after explicit deletion."""
        latest = self.latest
        if (
            latest is not None
            and latest.valid
            and (
                latest.source_revision == self.revision
                or (self.last_checked_revision == self.revision and latest.capture_seq == self.last_capture_seq)
            )
        ):
            return "unchanged"
        if self.failed_revision == self.revision and self.capture_status in _CACHED_FAILURES.values():
            return "cached"
        return "capture"


@dataclass(frozen=True)
class _Cleanup:
    status: str | None = None
    reason: str | None = None
    rows: int = 0
    stored_bytes: int = 0


@dataclass(frozen=True)
class _Failure:
    """D8/D13: codes only, so no traceback keeps a captured design alive past its handler."""

    code: str
    cached: bool = False
    exception: str | None = None
    snapshot_code: str | None = None


@dataclass(frozen=True)
class _Read:
    kind: str
    observed: _Observed | None = None
    encoded: EncodedQuickDesign | None = None
    failure: _Failure | None = None
    state: SafetyState | None = None


def _app_session() -> Session:
    from src.database import get_engine

    return Session(get_engine())


def database_free_bytes(session: Session) -> int:
    """Free bytes on the SQLite file's volume; an unknown location is a storage failure."""
    database = session.get_bind().url.database
    if not database or database == ":memory:":
        raise OSError("quick history requires a file-backed SQLite database")
    return shutil.disk_usage(os.path.dirname(os.path.abspath(database))).free


def _sqlite_message(exc: BaseException) -> str | None:
    error = exc.orig if isinstance(exc, DBAPIError) else exc
    return str(error).lower() if isinstance(error, sqlite3.Error) else None


def is_sqlite_busy(exc: BaseException) -> bool:
    """The one reading of SQLite busy/locked errors, shared with the C6 review writer."""
    message = _sqlite_message(exc)
    return message is not None and any(marker in message for marker in _BUSY_MARKERS)


def _failure_code(exc: BaseException) -> str:
    """D8: busy is never persisted; only content codes from capture/encode are cached."""
    if is_sqlite_busy(exc):
        return "skipped_busy"
    message = _sqlite_message(exc)
    if message is not None:
        return "failed_storage" if any(marker in message for marker in _STORAGE_MARKERS) else "failed_internal"
    return "failed_storage" if isinstance(exc, OSError) else "failed_internal"


def _describe(exc: BaseException, *, cacheable: bool = False) -> _Failure:
    """Only the capture/encode/round-trip path is ``cacheable``; callers drop ``exc`` right after."""
    snapshot_code = exc.code if isinstance(exc, SnapshotError) else None
    cached = _CACHED_FAILURES.get(snapshot_code or "") if cacheable else None
    return _Failure(cached or _failure_code(exc), cached is not None, type(exc).__name__, snapshot_code)


def _latest_scheduled(project_id: int) -> Any:
    return (
        select(DesignQuickSnapshot)
        .where(DesignQuickSnapshot.project_id == project_id, DesignQuickSnapshot.origin == "scheduled")
        .order_by(DesignQuickSnapshot.capture_seq.desc())
        .limit(1)
    )


def _latest_identity(session: Session, project_id: int) -> tuple[str, int] | None:
    statement = _latest_scheduled(project_id).with_only_columns(DesignQuickSnapshot.id, DesignQuickSnapshot.capture_seq)
    row = session.execute(statement).one_or_none()
    return (row.id, row.capture_seq) if row is not None else None


def _verified_latest(session: Session, project_id: int) -> _Latest | None:
    row = session.scalars(_latest_scheduled(project_id)).one_or_none()
    if row is None:
        return None
    _payload = row.payload  # loading stays outside the deterministic codec-failure boundary
    try:
        decode_stored_quick_design(row, project_id)
    except SnapshotError:
        valid = False
    else:
        valid = True
    return _Latest(row.id, row.capture_seq, row.source_revision, row.restorable_hash, valid)


def _observe(session: Session, project_id: int, owner_id: int | None) -> _Observed:
    revision = read_design_revision(session, project_id)
    table = DesignQuickStatus.__table__
    status = session.execute(
        select(
            table.c.last_checked_revision, table.c.last_capture_seq, table.c.failed_revision, table.c.capture_status
        ).where(table.c.project_id == project_id)
    ).one_or_none()
    recorded = status is not None
    return _Observed(
        owner_id=owner_id,
        revision=revision,
        latest=_verified_latest(session, project_id),
        last_checked_revision=status.last_checked_revision if recorded else None,
        last_capture_seq=status.last_capture_seq if recorded else 0,
        failed_revision=status.failed_revision if recorded else None,
        capture_status=status.capture_status if recorded else None,
    )


def _write_status(session: Session, project_id: int, values: dict[str, Any]) -> None:
    """UPDATE-then-INSERT: the insert guard fires before conflict resolution (D7)."""
    table = DesignQuickStatus.__table__
    changed = session.execute(update(table).where(table.c.project_id == project_id).values(**values)).rowcount
    if not changed:
        session.execute(
            insert(table).values(key=f"project:{project_id}", project_id=project_id, last_capture_seq=0, **values)
        )


class _Unit:
    def __init__(
        self,
        project_id: int,
        policy: QuickHistoryPolicy,
        session_factory: Callable[[], Session],
        timestamp: datetime,
        clock: Callable[[], float],
        stop: threading.Event | None,
        free_bytes: Callable[[Session], int],
    ) -> None:
        self.project_id = project_id
        self.policy = policy
        self.session_factory = session_factory
        self.timestamp = timestamp
        self.clock = clock
        self.stop = stop
        self.free_bytes = free_bytes
        self.deadline = float("inf")

    def stopping(self) -> bool:
        return self.stop is not None and self.stop.is_set()

    def result(self, **values: Any) -> QuickUnitResult:
        return QuickUnitResult(self.project_id, **values)

    def _outcome(
        self, code: str | None, cleanup: _Cleanup, *, persisted: bool = True, captured_seq: int | None = None
    ) -> QuickUnitResult:
        return self.result(
            capture_status=code,
            cleanup_status=cleanup.status,
            cleanup_reason=cleanup.reason,
            captured_seq=captured_seq,
            deleted_rows=cleanup.rows,
            deleted_bytes=cleanup.stored_bytes,
            persisted=persisted,
        )

    def _values(self, code: str | None, cleanup: _Cleanup | None = None, **fields: Any) -> dict[str, Any]:
        cleanup = cleanup or _Cleanup()
        return {
            "capture_status": code,
            "checked_at": self.timestamp,
            "cleanup_status": cleanup.status,
            "cleanup_reason": cleanup.reason,
            **fields,
        }

    def _interruption(self) -> str | None:
        """D9: checked between phases only; a running statement or codec call is never interrupted."""
        if self.stopping():
            return "stopped"
        return "deadline" if self.clock() >= self.deadline else None

    def run(self) -> QuickUnitResult:
        try:
            read = self._read()
        except Exception as exc:
            read = _Read("failed", failure=_describe(exc))
        if read.kind == "absent":
            return self.result(absent=True)
        if read.kind in ("recycled", "unowned"):
            return self._record_lifecycle(read.kind)
        if read.kind == "paused":
            return self._safety_pause(read.state)
        if read.kind == "failed":
            assert read.failure is not None
            return self._failed(read.failure, read.observed)
        observed = read.observed
        assert observed is not None
        if read.failure is not None:
            assert read.encoded is None
            failure = read.failure
            if read.kind == "quota":
                return self._quota_pause(observed, failure.code)
            # A determined physical-floor shortage or codec/commit fault keeps old history.
            return self._failed(failure, observed, expected_latest=observed.latest_identity)
        if read.kind == "capture":
            assert read.encoded is not None
            return self._after_encoding(observed, read.encoded)
        if read.kind in ("stopped", "deadline"):
            return self._interrupted(observed, read.kind)
        return self._standalone(observed, read.kind)

    def _read(self) -> _Read:
        """D3/D4: lifecycle, safety, full tag, status and verified latest share one read snapshot."""
        with self.session_factory() as session:
            begin_snapshot(session, write=False)
            project = session.execute(project_lifecycle_query(self.project_id)).one_or_none()
            if project is None:
                return _Read("absent")
            lifecycle = project_lifecycle(project)
            if lifecycle != "active":
                return _Read(lifecycle)
            # H2: unconfigured/broken accounting pauses before any capture or latest decode.
            state = read_safety_state(session)
            if not state.valid or not state.configured:
                return _Read("paused", state=state)
            observed = _observe(session, self.project_id, project.owner_id)
            interruption = self._interruption()
            if interruption is not None:
                return _Read(interruption, observed)
            if observed.decision != "capture":
                return _Read(observed.decision, observed)
            try:
                encoded = self._capture(session)
            except Exception as exc:
                return _Read("failed", observed, failure=_describe(exc, cacheable=True))
            # H2: exact p and fresh ledger/free space decide before any writer; no silent old floor.
            try:
                free = self.free_bytes(session)
            except OSError:
                return _Read("capture", observed, failure=_Failure("failed_storage"))
            reason = scheduled_refusal(state, encoded.stored_bytes, free)
            # Null/unconfigured/broken accounting already paused above, so only quota/floor remain.
            if reason == STORAGE_FLOOR:
                return _Read("capture", observed, failure=_Failure("failed_storage"))
            if reason is not None:
                return _Read("quota", observed, failure=_Failure(reason))
            return _Read("capture", observed, encoded=encoded)

    def _capture(self, session: Session) -> EncodedQuickDesign:
        """Capture inside the read snapshot; only the verified encoded value survives."""
        design = capture_project_design(session, self.project_id)
        session.rollback()
        encoded = encode_quick_design(design)
        del design
        decode_quick_design(encoded)
        return encoded

    def _after_encoding(self, observed: _Observed, encoded: EncodedQuickDesign) -> QuickUnitResult:
        interruption = self._interruption()
        if interruption is not None:
            return self._interrupted(observed, interruption)
        latest = observed.latest
        if latest is not None and latest.valid and latest.restorable_hash == encoded.restorable_hash:
            return self._standalone(observed, "checked")
        return self._publish(observed, encoded)

    def _interrupted(self, observed: _Observed, interruption: str) -> QuickUnitResult:
        if interruption == "stopped":
            return self.result(stopped=True)
        code = observed.capture_status if observed.decision == "cached" else "deadline_exceeded"
        cleanup = _Cleanup(reason="deadline_exceeded")
        return self._outcome(code, cleanup, persisted=self._follow_up(self._values(code, cleanup)))

    def _record_lifecycle(self, lifecycle: str) -> QuickUnitResult:
        """Recycled/unowned history is retained; cleanup is not evaluated."""
        if self.stopping():
            return self.result(stopped=True)
        code = f"skipped_{lifecycle}"
        return self.result(capture_status=code, persisted=self._follow_up(self._values(code)))

    def _safety_pause(self, state: SafetyState) -> QuickUnitResult:
        """NULL/unconfigured pauses both capture and retention; broken accounting is a real failure."""
        if self.stopping():
            return self.result(stopped=True)
        if state.valid:
            cleanup = _Cleanup("cleanup_suspended", SAFETY_UNCONFIGURED)
            self._log_pause(cleanup)
            return self._outcome(None, cleanup, persisted=self._follow_up(self._values(None, cleanup)))
        cleanup = _Cleanup("cleanup_suspended", ACCOUNTING_UNAVAILABLE)
        logger.warning(
            "Quick history accounting unavailable project_id=%s; automatic capture and cleanup paused",
            self.project_id,
        )
        code = "failed_internal"
        return self._outcome(code, cleanup, persisted=self._follow_up(self._values(code, cleanup)))

    def _failed(self, failure: _Failure, observed: _Observed | None, *, expected_latest: Any = _ANY) -> QuickUnitResult:
        """A failing unit deletes nothing and evaluates no cleanup; busy is never recorded."""
        self._log_failure(failure)
        if failure.code == "skipped_busy":
            return self.result(capture_status=failure.code)
        fields = {"failed_revision": observed.revision} if failure.cached and observed is not None else {}
        persisted = self._follow_up(self._values(failure.code, **fields), expected_latest=expected_latest)
        return self.result(capture_status=failure.code, persisted=persisted)

    def _recheck(self, session: Session, observed: _Observed) -> str | None:
        """Leases are process-local; under the writer this is the cross-process guard (H1)."""
        project = session.execute(project_lifecycle_query(self.project_id)).one_or_none()
        if project is None:
            return "absent"
        if read_design_revision(session, self.project_id) != observed.revision:
            return "revision"
        if project_lifecycle(project) != "active" or project.owner_id != observed.owner_id:
            return "state"
        if _latest_identity(session, self.project_id) != observed.latest_identity:
            return "state"
        return None

    def _commit_mismatch(self, session: Session, observed: _Observed, mismatch: str) -> QuickUnitResult:
        if mismatch == "absent":
            session.rollback()
            return self.result(absent=True)
        keep = observed.decision == "cached" and mismatch != "revision"
        code = observed.capture_status if keep else "skipped_changed"
        cleanup = _Cleanup(reason="changed")
        _write_status(session, self.project_id, self._values(code, cleanup))
        session.commit()
        return self._outcome(code, cleanup)

    def _clean(self, session: Session, *, latest_valid: bool) -> _Cleanup:
        """D6: rows, ages and pins are read under the writer; only next_batch is deleted."""
        policy = self.policy
        if not (policy.age.enabled or policy.size.enabled):
            return _Cleanup()
        plan = plan_quick_retention(
            retention_rows(session, self.project_id, age_cutoff(policy, self.timestamp)),
            policy,
            pinned_ids=active_pin_ids(session, self.project_id),
            lifecycle="active",
            latest_valid=latest_valid,
        )
        deleted = delete_quick_snapshots(session, self.project_id, [row.id for row in plan.next_batch])
        status = plan.projected_cleanup_status
        reason = "latest_unusable" if status == "cleanup_suspended" else None
        return _Cleanup(status, reason, deleted.rows, deleted.stored_bytes)

    def _admission(self, session: Session, stored_bytes: int) -> str | None:
        """H2: exact p, fresh S/P/A/R/F and lifecycle under this same physical writer."""
        state = read_safety_state(session)
        if not state.valid:
            return ACCOUNTING_UNAVAILABLE
        if not state.configured:
            return SAFETY_UNCONFIGURED
        try:
            free = self.free_bytes(session)
        except OSError:
            return STORAGE_FLOOR
        return scheduled_refusal(state, stored_bytes, free)

    def _quota_pause(self, observed: _Observed, decision: str) -> QuickUnitResult:
        """Valid configured quota/reserve pause: no capture, one independent retention pass.

        The approved amendment only fires for a dirty design (decision=capture) whose ordinary
        physical floor passed. It rechecks safety/state under its own writer and never advances
        the checked revision or retries the refused payload. A refused admission transaction is
        never reused: the caller ends it first, so this is a separate ordinary retention writer.
        """
        base = QUOTA_REASONS[decision]
        interruption = self._interruption()
        if interruption is not None:
            return self._interrupted(observed, interruption)
        try:
            with self.session_factory() as session:
                begin_snapshot(session, write=True)
                mismatch = self._recheck(session, observed)
                if mismatch is not None:
                    return self._commit_mismatch(session, observed, mismatch)
                state = read_safety_state(session)
                if not state.valid:
                    session.rollback()
                    return self._safety_refusal(observed, ACCOUNTING_UNAVAILABLE)
                if not state.configured:
                    session.rollback()
                    return self._safety_refusal(observed, SAFETY_UNCONFIGURED)
                latest_valid = observed.latest is not None and observed.latest.valid
                cleanup = self._clean(session, latest_valid=latest_valid)
                reason = base + (f"_{cleanup.reason}" if cleanup.reason else "")
                cleanup = _Cleanup(cleanup.status, reason, cleanup.rows, cleanup.stored_bytes)
                _write_status(session, self.project_id, self._values(None, cleanup))
                session.commit()
        except Exception as exc:
            failure = _describe(exc)
            self._log_failure(failure)
            if failure.code == "skipped_busy":
                return self.result(capture_status=failure.code)
            fault = _Cleanup("cleanup_suspended", f"{base}_cleanup_failed")
            persisted = self._follow_up(
                self._values("failed_internal", fault), expected_latest=observed.latest_identity
            )
            return self._outcome("failed_internal", fault, persisted=persisted)
        self._log_pause(cleanup)
        return self._outcome(None, cleanup)

    def _publish(self, observed: _Observed, encoded: EncodedQuickDesign) -> QuickUnitResult:
        """A dirty unit; one admission writer either inserts, or a refusal ends before retention."""
        decision: str | None = None
        try:
            with self.session_factory() as session:
                begin_snapshot(session, write=True)
                mismatch = self._recheck(session, observed)
                if mismatch is not None:
                    return self._commit_mismatch(session, observed, mismatch)
                decision = self._admission(session, encoded.stored_bytes)
                if decision == STORAGE_FLOOR:
                    session.rollback()
                    self._log_failure(_Failure("failed_storage"))
                    return self.result(capture_status="failed_storage")
                if decision in (SAFETY_UNCONFIGURED, ACCOUNTING_UNAVAILABLE):
                    session.rollback()
                    return self._safety_refusal(observed, decision)
                if decision is None:
                    return self._publish_in(session, observed, encoded)
                # A quota refusal ends this admission transaction with no history DML; retention
                # only runs afterwards in its own ordinary writer.
                session.rollback()
        except Exception as exc:
            failure = _describe(exc)
            self._log_failure(failure)
            if failure.code == "skipped_busy":
                return self.result(capture_status=failure.code)
            if decision in QUOTA_REASONS:
                fault = _Cleanup("cleanup_suspended", f"{QUOTA_REASONS[decision]}_cleanup_failed")
                persisted = self._follow_up(
                    self._values("failed_internal", fault), expected_latest=observed.latest_identity
                )
                return self._outcome("failed_internal", fault, persisted=persisted)
            return self._failed(failure, observed, expected_latest=observed.latest_identity)
        return self._quota_pause(observed, decision)

    def _publish_in(self, session: Session, observed: _Observed, encoded: EncodedQuickDesign) -> QuickUnitResult:
        """D5: insert, cleanup and status commit atomically for an admitted capture."""
        identity = insert_quick_snapshot(
            session,
            self.project_id,
            encoded,
            "scheduled",
            source_revision=observed.revision,
            label=AUTOMATIC_LABEL,
            created_at=self.timestamp,
        )
        latest_valid = True  # the fresh, verified insert is the new usable anchor
        cleanup = self._clean(session, latest_valid=latest_valid)
        fields = {"last_checked_revision": observed.revision, "failed_revision": None}
        values = self._values("captured", cleanup, last_captured_at=self.timestamp, **fields)
        _write_status(session, self.project_id, values)
        session.commit()
        return self._outcome("captured", cleanup, captured_seq=identity.capture_seq)

    def _log_pause(self, cleanup: _Cleanup) -> None:
        """Routine quota pauses stay DEBUG; an actual deletion or cleanup fault stays visible."""
        if cleanup.rows or cleanup.reason is not None and cleanup.reason.endswith("_cleanup_failed"):
            logger.info(
                "Quick history paused unit acted project_id=%s deleted_rows=%s reason=%s",
                self.project_id,
                cleanup.rows,
                cleanup.reason,
            )
            return
        logger.debug(
            "Quick history unit paused project_id=%s cleanup_status=%s reason=%s",
            self.project_id,
            cleanup.status,
            cleanup.reason,
        )

    def _safety_refusal(self, observed: _Observed, reason: str) -> QuickUnitResult:
        """A configured budget was removed or the ledger broke between read and writer."""
        if reason == ACCOUNTING_UNAVAILABLE:
            cleanup = _Cleanup("cleanup_suspended", ACCOUNTING_UNAVAILABLE)
            logger.warning(
                "Quick history accounting unavailable project_id=%s; automatic capture and cleanup paused",
                self.project_id,
            )
            return self._outcome(
                "failed_internal", cleanup, persisted=self._follow_up(self._values("failed_internal", cleanup))
            )
        cleanup = _Cleanup("cleanup_suspended", SAFETY_UNCONFIGURED)
        self._log_pause(cleanup)
        return self._outcome(None, cleanup, persisted=self._follow_up(self._values(None, cleanup)))

    def _standalone(self, observed: _Observed, decision: str) -> QuickUnitResult:
        """Unchanged, checked and cached-failure units clean in their own writer."""
        code = observed.capture_status if decision == "cached" else decision
        fields = {} if decision == "cached" else {"last_checked_revision": observed.revision, "failed_revision": None}
        try:
            with self.session_factory() as session:
                begin_snapshot(session, write=True)
                mismatch = self._recheck(session, observed)
                if mismatch is not None:
                    return self._commit_mismatch(session, observed, mismatch)
                state = read_safety_state(session)
                if not state.valid or not state.configured:
                    session.rollback()
                    return self._safety_refusal(
                        observed, ACCOUNTING_UNAVAILABLE if not state.valid else SAFETY_UNCONFIGURED
                    )
                latest_valid = observed.latest is not None and observed.latest.valid
                cleanup = self._clean(session, latest_valid=latest_valid)
                _write_status(session, self.project_id, self._values(code, cleanup, **fields))
                session.commit()
        except Exception as exc:
            failure = _describe(exc)
        else:
            return self._outcome(code, cleanup)
        self._log_failure(failure)
        if failure.code == "skipped_busy":
            return self.result(capture_status=failure.code)
        failed = _Cleanup(reason="cleanup_failed")
        values = self._values(code, failed, **fields)
        persisted = self._follow_up(values, expected_latest=observed.latest_identity)
        return self._outcome(code, failed, persisted=persisted)

    def _follow_up(self, values: dict[str, Any], *, expected_latest: Any = _ANY) -> bool:
        """Best-effort status write: skipped once stop is set, logged on failure, never retried."""
        if self.stopping():
            return False
        try:
            with self.session_factory() as session:
                begin_snapshot(session, write=True)
                if session.scalar(select(Project.id).where(Project.id == self.project_id)) is None:
                    return False
                if expected_latest is not _ANY and _latest_identity(session, self.project_id) != expected_latest:
                    return False
                _write_status(session, self.project_id, values)
                session.commit()
                return True
        except Exception as exc:
            logger.warning(
                "Quick history status not recorded project_id=%s exception=%s", self.project_id, type(exc).__name__
            )
            return False

    def _log_failure(self, failure: _Failure) -> None:
        level = logging.INFO if failure.code == "skipped_busy" else logging.WARNING
        logger.log(
            level,
            "Quick history unit failure project_id=%s failure=%s exception=%s code=%s",
            self.project_id,
            failure.code,
            failure.exception,
            failure.snapshot_code,
        )


def _quiet_reason(reason: str | None) -> bool:
    """Only a fault-free known pause reason is routine; any suffix (unusable anchor, cleanup fault) stays visible."""
    return reason in _QUIET_PAUSE_REASONS


def _log_result(result: QuickUnitResult) -> QuickUnitResult:
    """Routine recorded outcomes stay at DEBUG so a 300 s round does not flood the log."""
    routine = result.capture_status in _QUIET_OUTCOMES or (
        result.capture_status is None and _quiet_reason(result.cleanup_reason)
    )
    quiet = routine and result.persisted and not result.deleted_rows
    logger.log(
        logging.DEBUG if quiet else logging.INFO,
        "Quick history unit project_id=%s capture_status=%s cleanup_status=%s cleanup_reason=%s "
        "captured_seq=%s deleted_rows=%s deleted_bytes=%s persisted=%s absent=%s stopped=%s",
        result.project_id,
        result.capture_status,
        result.cleanup_status,
        result.cleanup_reason,
        result.captured_seq,
        result.deleted_rows,
        result.deleted_bytes,
        result.persisted,
        result.absent,
        result.stopped,
    )
    return result


def run_quick_project_unit(
    project_id: int,
    *,
    policy: QuickHistoryPolicy,
    session_factory: Callable[[], Session] = _app_session,
    now: Callable[[], datetime] = datetime.utcnow,
    clock: Callable[[], float] = time.monotonic,
    stop: threading.Event | None = None,
    free_bytes: Callable[[Session], int] = database_free_bytes,
    deadline_seconds: float = UNIT_DEADLINE_SECONDS,
) -> QuickUnitResult:
    """Synchronous and worker-thread safe; each unit opens and closes its own sessions.

    D2 admission: process heavy slot first, then the shared project lease (the
    lease is released before the slot); either conflict returns ``skipped_busy``
    without touching the database.
    """
    unit = _Unit(project_id, policy, session_factory, now(), clock, stop, free_bytes)
    if unit.stopping():
        return _log_result(unit.result(stopped=True))
    unit.deadline = clock() + deadline_seconds
    with ExitStack() as admission:
        try:
            admission.enter_context(c6_heavy_slot())
            admission.enter_context(project_history_access(project_id))
        except SnapshotError as exc:
            if exc.code != "BASELINE_BUSY":
                raise
            return _log_result(unit.result(capture_status="skipped_busy"))
        return _log_result(unit.run())
