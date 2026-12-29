"""C6 S3b-3 durable restore outcomes: the receipt view, actor-bound lookup, project list and protection link.

Readers only. The caller owns current-admin authorization, the shared project history lease and one
coherent read ``BEGIN`` (``archive_scope``). An apply waits for the heavy slot before it takes the
exclusive lease, so a lookup can run during that wait: it then answers ``BASELINE_BUSY`` instead of
"not committed". Once a lookup holds the shared lease no apply can commit until it ends. Receipts reference their snapshots by scalar ids
only, so they outlive a deleted target or protection.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickSnapshot, DesignRestoreRequest
from src.services import design_baseline_state_service as baseline_state
from src.services.design_baseline_access_service import AdminArchiveScope
from src.services.design_snapshot_service import SnapshotError

_RECEIPTS = DesignRestoreRequest.__table__
_QUICK = DesignQuickSnapshot.__table__
_ITEM_COLUMNS = (
    _RECEIPTS.c.id,
    _RECEIPTS.c.request_id,
    _RECEIPTS.c.committed_at,
    _RECEIPTS.c.actor_username,
    _RECEIPTS.c.target_id,
    _RECEIPTS.c.target_origin,
    _RECEIPTS.c.target_hash,
    _RECEIPTS.c.protection_id,
    _RECEIPTS.c.resulting_revision,
    _RECEIPTS.c.retired_proposals,
)


def _request_not_found() -> SnapshotError:
    return SnapshotError(
        "没有找到这次恢复的完成记录（未提交或不属于当前管理员）；请勿自动重试，需要时请重新预览后再确认",
        "RESTORE_REQUEST_NOT_FOUND",
        404,
    )


def _utc(value: datetime) -> str:
    return value.isoformat(timespec="microseconds") + "Z"


def _summary(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "request_id": row["request_id"],
        "committed_at": _utc(row["committed_at"]),
        "actor_username": row["actor_username"],
        "target": {"id": row["target_id"], "origin": row["target_origin"], "content_hash": row["target_hash"]},
        "resulting_revision": row["resulting_revision"],
        "retired_proposals": row["retired_proposals"],
    }


def receipt_view(row: Mapping[str, Any]) -> dict[str, Any]:
    """The immutable receipt: what apply returned at its commit and what a later lookup returns."""
    return {
        **_summary(row),
        "protection": {"id": row["protection_id"], "content_hash": row["protection_hash"]},
        "detail": json.loads(row["receipt_json"]),
    }


def request_statement(project_id: int, actor_user_id: int, request_id: str) -> Select[Any]:
    """The committed row of one (project, actor, request) identity: replay, read-back and lookup."""
    return select(_RECEIPTS).where(
        _RECEIPTS.c.project_id == project_id,
        _RECEIPTS.c.actor_user_id == actor_user_id,
        _RECEIPTS.c.request_id == request_id,
    )


def find_receipt(scope: AdminArchiveScope, request_id: str) -> dict[str, Any]:
    """The current admin's own committed request; 409 while a restore of the project is pending, else the one 404."""
    pending = baseline_state.restore_is_pending(scope.project_id)
    statement = request_statement(scope.project_id, scope.user_id, request_id)
    row = scope.session.execute(statement).mappings().one_or_none()
    if row is None:
        raise baseline_state.refuse_pending_restore() if pending else _request_not_found()
    return receipt_view(row)


def _items(project_id: int) -> Select[Any]:
    retained = exists().where(_QUICK.c.project_id == _RECEIPTS.c.project_id, _QUICK.c.id == _RECEIPTS.c.protection_id)
    return select(*_ITEM_COLUMNS, retained.label("retained")).where(_RECEIPTS.c.project_id == project_id)


def _item(row: Mapping[str, Any]) -> dict[str, Any]:
    return {**_summary(row), "protection": {"id": row["protection_id"], "retained": bool(row["retained"])}}


def list_receipts(scope: AdminArchiveScope, limit: int, before: int | None) -> dict[str, Any]:
    """Every current admin sees the project's receipts, newest commit first, in keyset pages."""
    session, project_id = scope.session, scope.project_id
    statement = _items(project_id)
    if before is not None:
        statement = statement.where(_RECEIPTS.c.id < before)
    rows = session.execute(statement.order_by(_RECEIPTS.c.id.desc()).limit(limit + 1)).mappings().all()
    total = session.scalar(select(func.count()).select_from(_RECEIPTS).where(_RECEIPTS.c.project_id == project_id))
    page = rows[:limit]
    return {
        "items": [_item(row) for row in page],
        "total": total,
        "limit": limit,
        "next_before": page[-1]["id"] if len(rows) > limit else None,
    }


def protection_receipt(session: Session, project_id: int, protection_id: str) -> dict[str, Any] | None:
    """The list item of the apply that stored this protection; None for any other snapshot."""
    statement = _items(project_id).where(_RECEIPTS.c.protection_id == protection_id).order_by(_RECEIPTS.c.id)
    row = session.execute(statement.limit(1)).mappings().first()
    return None if row is None else _item(row)
