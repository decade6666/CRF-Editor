"""C6 S3b-1: an administrator retires long-expired Agent shared-definition proposals before restore.

Contract "C6 S3b-1 Expired-Proposal Retirement": under the shared project history lease (no C6
heavy slot), one short ``BEGIN IMMEDIATE`` reauthorizes, rejects at most 5000 long-expired rows of
the restore's retirement set, oldest first, with one audit event each, and reads both bounded
counts. Nothing design-related changes, and a retry retires only rows that still match.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from fastapi import Response
from sqlalchemy import ColumnElement, func, insert, or_, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from src.models.agent_access import AgentAuditEvent, AgentOperation
from src.services.design_baseline_access_service import AdminArchiveScope
from src.services.design_baseline_state_service import project_history_access
from src.services.design_restore_preview_service import MAX_RETIRABLE_PROPOSALS, begin_writer, retirement_clauses
from src.services.design_snapshot_service import SnapshotError

logger = logging.getLogger(__name__)

# Rejection is terminal, so the margin over the Agent module's naive local expiry clock only has
# to exceed clock corrections (DST, NTP steps); a longer one prolongs a flooded project's lockout.
RETIREMENT_MARGIN = timedelta(hours=2)
RETIREMENT_BATCH = 5000
COUNT_CAP = MAX_RETIRABLE_PROPOSALS + 1
AUDIT_TOOL = "shared_change.expired_retire"


def _writer_busy() -> SnapshotError:
    return SnapshotError("项目正在写入，请稍后重新作废过期提案", "BASELINE_BUSY", 409)


def _failed() -> SnapshotError:
    return SnapshotError("过期提案作废未完成或结果未确认，请重新执行以查看剩余数量", "PROPOSAL_RETIREMENT_FAILED", 500)


def _restore_set(project_id: int) -> list[ColumnElement[bool]]:
    return [AgentOperation.__table__.c.project_id == project_id, *retirement_clauses()]


def _long_expired(project_id: int, cutoff: datetime) -> list[ColumnElement[bool]]:
    """Typed column comparisons: a raw bind of a whole-second cutoff would miss the equal boundary."""
    expires_at = AgentOperation.__table__.c.expires_at
    return [*_restore_set(project_id), or_(expires_at.is_(None), expires_at <= cutoff)]


def _bounded_count(session: Session, clauses: Sequence[ColumnElement[bool]]) -> int:
    """Reads at most COUNT_CAP rows; COUNT_CAP itself means "more than 5000"."""
    table = AgentOperation.__table__
    capped = select(table.c.id).where(*clauses).limit(COUNT_CAP).subquery()
    return session.scalar(select(func.count()).select_from(capped))


def _select_batch(session: Session, clauses: Sequence[ColumnElement[bool]]) -> list[Any]:
    table = AgentOperation.__table__
    statement = select(table.c.id, table.c.credential_id).where(*clauses).order_by(table.c.id).limit(RETIREMENT_BATCH)
    return list(session.execute(statement))


def _retire_batch(session: Session, scope: AdminArchiveScope, clauses: Sequence[ColumnElement[bool]]) -> int:
    """One guarded set UPDATE plus one audit row per proposal; nothing is written when nothing matches."""
    batch = _select_batch(session, clauses)
    if not batch:
        return 0
    table = AgentOperation.__table__
    changed = session.execute(
        update(table)
        .where(*clauses, table.c.id <= batch[-1].id)
        .values(approval_state="rejected", updated_at=func.current_timestamp())
    ).rowcount
    if changed != len(batch):
        logger.error(
            "Expired proposal retirement guard failed project_id=%s selected=%s changed=%s",
            scope.project_id,
            len(batch),
            changed,
        )
        raise _failed()
    summary = json.dumps(
        {"reason": "expired_retire", "admin_id": scope.user_id, "admin_username": scope.username},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    session.execute(
        insert(AgentAuditEvent.__table__),
        [
            {
                "credential_id": row.credential_id,
                "project_id": scope.project_id,
                "operation_id": row.id,
                "actor_user_id": None,
                "tool_name": AUDIT_TOOL,
                "result_code": "rejected",
                "summary_json": summary,
            }
            for row in batch
        ],
    )
    return len(batch)


def retire_expired_proposals(scope: AdminArchiveScope, *, response: Response | None = None) -> dict[str, int]:
    """Current-admin and monotone: an unconfirmed outcome is resolved by calling again."""
    assert scope.project_id is not None
    project_id, session = scope.project_id, scope.session
    with project_history_access(project_id):
        try:
            begin_writer(session, _writer_busy)
            scope.authorize(response=response)
            expired = _long_expired(project_id, datetime.now() - RETIREMENT_MARGIN)
            retired = _retire_batch(session, scope, expired)
            counts = {
                "retired": retired,
                "remaining": _bounded_count(session, expired),
                "proposal_count": _bounded_count(session, _restore_set(project_id)),
            }
            if retired:
                session.commit()
        except DBAPIError as exc:
            logger.error(
                "Expired proposal retirement failed project_id=%s actor_user_id=%s exception=%s",
                project_id,
                scope.user_id,
                type(exc).__name__,
            )
            raise _failed() from None
        finally:
            if session.in_transaction():
                session.rollback()
    logger.info(
        "Expired proposals retired project_id=%s actor_user_id=%s retired=%s remaining=%s proposal_count=%s",
        project_id,
        scope.user_id,
        counts["retired"],
        counts["remaining"],
        counts["proposal_count"],
    )
    return counts
