"""Explicit quick-only deletion under the caller's exclusive current-admin writer."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.models.design_baseline import DesignBaseline
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot
from src.services.design_baseline_access_service import AdminArchiveScope
from src.services.design_quick_storage_service import delete_quick_snapshots
from src.services.design_snapshot_service import SnapshotError

logger = logging.getLogger(__name__)


def _busy() -> SnapshotError:
    return SnapshotError("快速历史正在用于审阅，暂时不能删除", "BASELINE_BUSY", 409)


def _target(scope: AdminArchiveScope, snapshot_id: str) -> dict[str, Any]:
    quick = DesignQuickSnapshot.__table__
    formal = DesignBaseline.__table__
    row = (
        scope.session.execute(
            select(quick.c.id, quick.c.capture_seq, quick.c.origin, quick.c.stored_bytes).where(
                quick.c.project_id == scope.project_id, quick.c.id == snapshot_id
            )
        )
        .mappings()
        .one_or_none()
    )
    formal_id = scope.session.scalar(
        select(formal.c.id).where(formal.c.project_id == scope.project_id, formal.c.id == snapshot_id)
    )
    if row is not None and formal_id is not None:
        raise SnapshotError("历史记录标识冲突，无法安全删除", "BASELINE_INTEGRITY_FAILED", 500)
    if row is None:
        raise SnapshotError("快速快照不存在或不属于本项目", "QUICK_SNAPSHOT_NOT_FOUND", 404)
    return dict(row)


def _check_pin(scope: AdminArchiveScope, snapshot_id: str) -> None:
    review = DesignQuickReview.__table__
    pinned = scope.session.scalar(
        select(review.c.id)
        .where(
            review.c.project_id == scope.project_id,
            review.c.target_id == snapshot_id,
            review.c.consumed_at.is_(None),
            review.c.expires_at > func.current_timestamp(),
        )
        .limit(1)
    )
    if pinned is not None:
        raise _busy()


def delete_snapshot(scope: AdminArchiveScope, snapshot_id: str) -> dict[str, Any]:
    """Never decode payloads, prune other rows, reset status or touch retained files."""
    assert scope.project_id is not None
    try:
        metadata = _target(scope, snapshot_id)
        _check_pin(scope, snapshot_id)
        delete_quick_snapshots(scope.session, scope.project_id, [snapshot_id])
        scope.session.commit()
    except SnapshotError:
        scope.session.rollback()
        raise
    except Exception as exc:
        scope.session.rollback()
        if isinstance(exc, IntegrityError) and "pinned quick snapshot" in str(exc.orig):
            raise _busy() from None
        logger.error(
            "Quick history delete unconfirmed project_id=%s exception=%s", scope.project_id, type(exc).__name__
        )
        raise SnapshotError(
            "快速历史删除结果未确认，请重新读取列表核对，不要自动重试", "QUICK_SNAPSHOT_DELETE_FAILED", 500
        ) from None
    logger.info(
        "Quick history deleted project_id=%s capture_seq=%s origin=%s actor_user_id=%s",
        scope.project_id,
        metadata["capture_seq"],
        metadata["origin"],
        scope.user_id,
    )
    return {"deleted": True, **metadata}
