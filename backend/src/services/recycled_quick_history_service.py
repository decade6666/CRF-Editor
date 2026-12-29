"""Recycled-project quick-history pre-cleanup under current-admin control."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.dependencies import get_current_user, require_admin
from src.models.design_quick import DesignQuickSnapshot
from src.models.project import Project
from src.services import project_purge_service
from src.services.design_baseline_access_service import AdminArchiveScope, begin_snapshot
from src.services.design_baseline_state_service import project_history_access, project_history_removal
from src.services.design_quick_reader import active_pin_ids
from src.services.design_quick_storage_service import (
    QuickDeletionCandidate,
    delete_quick_snapshots,
    take_deletion_batch,
)
from src.services.design_snapshot_service import SnapshotError

logger = logging.getLogger(__name__)


def _busy() -> SnapshotError:
    return SnapshotError("快速历史正在用于审阅，暂时不能删除", "BASELINE_BUSY", 409)


def _project_id(scope: AdminArchiveScope) -> int:
    if scope.project_id is None:
        raise HTTPException(404, "项目不存在或不在回收站")
    return scope.project_id


def _authorize_recycled(scope: AdminArchiveScope) -> Project:
    user = get_current_user(token=scope.token, session=scope.session)
    require_admin(user)
    project = scope.session.get(Project, _project_id(scope), populate_existing=True)
    if project is None or project.deleted_at is None:
        raise HTTPException(404, "项目不存在或不在回收站")
    return project


def _build_view(scope: AdminArchiveScope, project: Project) -> dict[str, Any]:
    session = scope.session
    work = project_purge_service.measure_purge_work(session, [project.id])[project.id]
    pins = active_pin_ids(session, project.id)
    snapshots = DesignQuickSnapshot.__table__
    rows = session.execute(
        select(snapshots.c.id, snapshots.c.capture_seq, snapshots.c.origin, snapshots.c.stored_bytes)
        .where(snapshots.c.project_id == project.id)
        .order_by(snapshots.c.capture_seq)
    ).all()
    candidates = [
        QuickDeletionCandidate(row.id, row.capture_seq, row.stored_bytes) for row in rows if row.id not in pins
    ]
    batch = take_deletion_batch(candidates)
    origins = {row.id: row.origin for row in rows}
    return {
        "project_id": project.id,
        "project_name": project.name,
        "stored_bytes": work.stored_bytes,
        "snapshots": work.snapshots,
        "reviews": work.reviews,
        "receipts": work.receipts,
        "scheduled_count": sum(row.origin == "scheduled" for row in rows),
        "protection_count": sum(row.origin == "restore_protection" for row in rows),
        "last_capture_seq": rows[-1].capture_seq if rows else None,
        "limit_bytes": project_purge_service.PURGE_MAX_HISTORY_BYTES,
        "limit_rows": project_purge_service.PURGE_MAX_HISTORY_ROWS,
        "purge_block_reason": project_purge_service.purge_block_reason(work),
        "pinned_count": len(pins),
        "batch": {
            "snapshot_ids": [row.id for row in batch],
            "count": len(batch),
            "stored_bytes": sum(row.stored_bytes for row in batch),
            "scheduled_count": sum(origins[row.id] == "scheduled" for row in batch),
            "protection_count": sum(origins[row.id] == "restore_protection" for row in batch),
            "first_capture_seq": batch[0].capture_seq if batch else None,
            "last_capture_seq": batch[-1].capture_seq if batch else None,
        },
    }


def view_recycled_history(scope: AdminArchiveScope) -> dict[str, Any]:
    """Shared lease plus one read snapshot; no DML or file work."""
    project_id = _project_id(scope)
    try:
        with project_history_access(project_id):
            begin_snapshot(scope.session, write=False)
            project = _authorize_recycled(scope)
            result = _build_view(scope, project)
            scope.session.rollback()
            return result
    finally:
        if scope.session.in_transaction():
            scope.session.rollback()


def cleanup_recycled_history(scope: AdminArchiveScope, snapshot_ids: list[str]) -> dict[str, Any]:
    """Exclusive lease, one write transaction, exact ids and no file or receipt work."""
    project_id = _project_id(scope)
    try:
        with project_history_removal(project_id):
            begin_snapshot(scope.session, write=True)
            _authorize_recycled(scope)
            snapshots = DesignQuickSnapshot.__table__
            present = set(
                scope.session.scalars(
                    select(snapshots.c.id).where(snapshots.c.project_id == project_id, snapshots.c.id.in_(snapshot_ids))
                ).all()
            )
            if present != set(snapshot_ids):
                raise SnapshotError("快速历史已变化，请重新读取后再清理", "RECYCLED_HISTORY_CHANGED", 409)
            if active_pin_ids(scope.session, project_id).intersection(snapshot_ids):
                raise _busy()
            result = delete_quick_snapshots(scope.session, project_id, snapshot_ids)
            work = project_purge_service.measure_purge_work(scope.session, [project_id])[project_id]
            reason = project_purge_service.purge_block_reason(work)
            scope.session.commit()
    except SnapshotError:
        scope.session.rollback()
        raise
    except HTTPException:
        scope.session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001 - translate unknown outcome without retrying
        scope.session.rollback()
        if isinstance(exc, IntegrityError) and "pinned quick snapshot" in str(exc.orig):
            raise _busy() from None
        logger.error(
            "Recycled quick history cleanup unconfirmed project_id=%s exception=%s",
            project_id,
            type(exc).__name__,
        )
        raise SnapshotError(
            "快速历史清理结果未确认，请重新读取项目快速历史核对，不要自动重试",
            "RECYCLED_HISTORY_CLEANUP_FAILED",
            500,
        ) from None
    return {
        "deleted_count": result.rows,
        "deleted_bytes": result.stored_bytes,
        "purge_block_reason": reason,
    }
