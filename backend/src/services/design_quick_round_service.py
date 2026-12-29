"""Automatic quick-history round (C6 S2b).

One round loads the quick-history policy once, walks every project in keyset
pages (each page read in its own short session) and runs one quick unit per
project; lifecycle skips stay the unit's job. A unit that raises is logged and
counted as failed and the round goes on. Stop is honored before every page and
unit; a round is ``completed`` only if no stop arrived before it finished, even
during its last unit. The single ``key='round'`` row records ``completed``,
``stopped`` or ``failed_internal`` once, best effort; ``disabled`` is never
written here.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from src.config import QuickHistoryPolicy, load_config
from src.models.design_quick import DesignQuickStatus
from src.models.project import Project
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_baseline_state_service import yield_to_manual
from src.services.design_quick_capture_service import QuickUnitResult, _app_session, run_quick_project_unit
from src.services.design_snapshot_service import SnapshotError

logger = logging.getLogger(__name__)

ROUND_PAGE_SIZE = 100
ROUND_KEY = "round"
YIELD_TO_MANUAL_SECONDS = 30.0
_FAILED_OUTCOMES = frozenset(
    {"deadline_exceeded", "failed_limit", "failed_invalid", "failed_storage", "failed_internal"}
)


@dataclass(frozen=True)
class QuickRoundResult:
    """Round/log outcome; ``persisted`` tells whether the round row recorded it."""

    status: str
    units: int = 0
    captured: int = 0
    busy: int = 0
    failed: int = 0
    deleted_rows: int = 0
    deleted_bytes: int = 0
    persisted: bool = False


@dataclass
class _Tally:
    """Local accumulator owned by one round."""

    units: int = 0
    captured: int = 0
    busy: int = 0
    failed: int = 0
    deleted_rows: int = 0
    deleted_bytes: int = 0

    def add(self, result: QuickUnitResult | None) -> None:
        self.units += 1
        if result is None:
            self.failed += 1
            return
        self.captured += int(result.capture_status == "captured")
        self.busy += int(result.capture_status == "skipped_busy")
        # A cleanup fault keeps the capture decision as its status, so it is counted here.
        self.failed += int(result.capture_status in _FAILED_OUTCOMES or result.cleanup_reason == "cleanup_failed")
        self.deleted_rows += result.deleted_rows
        self.deleted_bytes += result.deleted_bytes


def configured_quick_policy() -> QuickHistoryPolicy:
    """Uncached read of the saved file, once per round (contract P2: never the ``get_config`` cache).

    A cache-miss read racing a save can reinsert the old config after ``cache_clear``;
    an automatic job must not keep deleting under such a stale rule. Errors fail closed.
    """
    return load_config().design_history.quick


def _project_page(session: Session, after_id: int | None, page_size: int) -> list[int]:
    statement = select(Project.id).order_by(Project.id).limit(page_size)
    if after_id is not None:
        statement = statement.where(Project.id > after_id)
    return list(session.scalars(statement))


def _stopping(stop: threading.Event | None) -> bool:
    return stop is not None and stop.is_set()


def _run_unit(unit: Callable[..., QuickUnitResult], project_id: int, **options: Any) -> QuickUnitResult | None:
    """Per-project isolation: only the type and snapshot code are logged, never the message."""
    try:
        return unit(project_id, **options)
    except Exception as exc:
        logger.warning(
            "Quick history round unit raised project_id=%s exception=%s code=%s",
            project_id,
            type(exc).__name__,
            exc.code if isinstance(exc, SnapshotError) else None,
        )
        return None


def _visit_projects(
    tally: _Tally,
    *,
    stop: threading.Event | None,
    session_factory: Callable[[], Session],
    page_size: int,
    unit: Callable[..., QuickUnitResult],
    unit_options: dict[str, Any],
) -> str:
    after_id: int | None = None
    while not _stopping(stop):
        with session_factory() as session:
            page = _project_page(session, after_id, page_size)
        for project_id in page:
            if _stopping(stop):
                return "stopped"
            yield_to_manual(stop, timeout=YIELD_TO_MANUAL_SECONDS)
            if _stopping(stop):
                return "stopped"
            tally.add(_run_unit(unit, project_id, stop=stop, session_factory=session_factory, **unit_options))
        if len(page) < page_size:
            # A stop during the last unit may have cut it short or suppressed its record.
            return "stopped" if _stopping(stop) else "completed"
        after_id = page[-1]
    return "stopped"


def _write_round(session: Session, values: dict[str, Any]) -> None:
    """UPDATE-then-INSERT, matching the per-project status writes (D7)."""
    table = DesignQuickStatus.__table__
    changed = session.execute(update(table).where(table.c.key == ROUND_KEY).values(**values)).rowcount
    if not changed:
        session.execute(insert(table).values(key=ROUND_KEY, project_id=None, last_capture_seq=0, **values))


def _record_round(session_factory: Callable[[], Session], status: str, now: Callable[[], datetime]) -> bool:
    """One best-effort attempt; a failure is logged and never retried."""
    try:
        with session_factory() as session:
            begin_snapshot(session, write=True)
            _write_round(session, {"round_status": status, "checked_at": now()})
            session.commit()
            return True
    except Exception as exc:
        logger.warning("Quick history round status not recorded status=%s exception=%s", status, type(exc).__name__)
        return False


def _log_round(result: QuickRoundResult, elapsed: float) -> QuickRoundResult:
    """Routine completed rounds stay at DEBUG so a 300 s loop does not flood the log."""
    eventful = result.captured or result.busy or result.failed or result.deleted_rows
    quiet = result.status == "completed" and result.persisted and not eventful
    logger.log(
        logging.DEBUG if quiet else logging.INFO,
        "Quick history round status=%s units=%s captured=%s busy=%s failed=%s deleted_rows=%s "
        "deleted_bytes=%s persisted=%s elapsed_seconds=%.3f",
        result.status,
        result.units,
        result.captured,
        result.busy,
        result.failed,
        result.deleted_rows,
        result.deleted_bytes,
        result.persisted,
        elapsed,
    )
    return result


def run_quick_round(
    *,
    policy_loader: Callable[[], QuickHistoryPolicy] = configured_quick_policy,
    stop: threading.Event | None = None,
    session_factory: Callable[[], Session] = _app_session,
    now: Callable[[], datetime] = datetime.utcnow,
    unit: Callable[..., QuickUnitResult] = run_quick_project_unit,
    page_size: int = ROUND_PAGE_SIZE,
    **unit_options: Any,
) -> QuickRoundResult:
    """Synchronous and worker-thread safe; ``unit_options`` reach every unit unchanged.

    Each unit receives ``now`` itself, so every unit reads a fresh clock value.
    A policy or enumeration failure ends the round as ``failed_internal``.
    """
    started = time.monotonic()
    tally = _Tally()
    try:
        policy = policy_loader()
        status = _visit_projects(
            tally,
            stop=stop,
            session_factory=session_factory,
            page_size=page_size,
            unit=unit,
            unit_options={"policy": policy, "now": now, **unit_options},
        )
    except Exception as exc:
        logger.warning("Quick history round failed exception=%s", type(exc).__name__)
        status = "failed_internal"
    persisted = _record_round(session_factory, status, now)
    result = QuickRoundResult(status, persisted=persisted, **vars(tally))
    return _log_round(result, time.monotonic() - started)
