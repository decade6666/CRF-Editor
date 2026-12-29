"""Current-admin quick-history pre-cleanup for recycled projects."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from src.config import get_config
from src.database import get_plain_session
from src.dependencies import _oauth2_scheme, get_current_user, require_admin
from src.routers.design_baselines import BaselineRoute
from src.schemas.recycled_quick_history import (
    RecycledHistoryCleanupRequest,
    RecycledHistoryCleanupResponse,
    RecycledQuickHistoryView,
)
from src.services import design_baseline_access_service as access
from src.services import recycled_quick_history_service as service
from src.services.design_snapshot_service import SnapshotError

router = APIRouter(tags=["admin-recycled-quick-history"], route_class=BaselineRoute)


def _path_project_id(request: Request) -> int:
    raw_id = request.path_params.get("project_id")
    if raw_id is None:
        raise HTTPException(422, "项目编号无效")
    try:
        project_id = int(raw_id)
    except ValueError as exc:
        raise HTTPException(422, "项目编号无效") from exc
    if not 0 < project_id < 2**63:
        raise HTTPException(422, "项目编号无效")
    return project_id


def _closed_query(request: Request) -> None:
    if len(request.scope.get("query_string", b"")) > 4096:
        raise SnapshotError("快速历史查询超出处理上限", "BASELINE_LIMIT_EXCEEDED", 413)
    keys = [key for key, _value in request.query_params.multi_items()]
    if keys:
        raise HTTPException(422, "快速历史查询参数无效")


def recycled_scope(
    request: Request,
    response: Response,
    token: str = Depends(_oauth2_scheme),
    session: Session = Depends(get_plain_session),
) -> access.AdminArchiveScope:
    """Preflight authentication only; services own lease, snapshot and reauthorization."""
    access.begin_snapshot(session, write=False)
    user = get_current_user(token=token, session=session, response=response)
    require_admin(user)
    project_id = _path_project_id(request)
    scope = access.AdminArchiveScope(session, user.id, user.username, get_config(), token, project_id)
    session.rollback()
    return scope


@router.get("/admin/recycled-projects/{project_id}/quick-history", response_model=RecycledQuickHistoryView)
def get_recycled_quick_history(
    request: Request, scope: access.AdminArchiveScope = Depends(recycled_scope)
) -> dict[str, Any]:
    _closed_query(request)
    return service.view_recycled_history(scope)


@router.post(
    "/admin/recycled-projects/{project_id}/quick-history/cleanup",
    response_model=RecycledHistoryCleanupResponse,
)
def cleanup_recycled_quick_history(
    request: Request,
    data: RecycledHistoryCleanupRequest,
    scope: access.AdminArchiveScope = Depends(recycled_scope),
) -> dict[str, Any]:
    _closed_query(request)
    return service.cleanup_recycled_history(scope, data.snapshot_ids)
