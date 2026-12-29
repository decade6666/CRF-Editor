"""管理员路由：身份查询 + 导入功能 + 用户管理"""

from datetime import datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.config import get_config, update_config
from src.database import get_plain_session, get_session
from src.dependencies import get_current_user, require_admin
from src.models.project import Project
from src.models.user import User
from src.services import project_purge_service
from src.services.project_size_service import estimate_recycled_project_sizes
from src.services.recycle_bin_cleanup_service import build_cleanup_plan
from src.services.user_admin_service import UserAdminService
from src.schemas.admin import (
    BatchCopyRequest,
    BatchMoveRequest,
    CleanupPolicyResponse,
    CleanupPolicyUpdateRequest,
    CleanupPreviewItem,
    CleanupRuleAge,
    CleanupRuleSize,
    MeResponse,
    UserCreateRequest,
    UserListItem,
    UserPasswordResetRequest,
    UserRenameRequest,
    UserResponse,
)
from src.schemas.project import ProjectBatchDeleteRequest, ProjectResponse
from src.services.project_clone_service import ProjectCloneService
from src.services.unique_name import first_free_name

router = APIRouter(tags=["admin"])

_MAX_IMPORT_SIZE = 200 * 1024 * 1024  # 200 MB


@router.get("/auth/me", response_model=MeResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """返回当前用户信息及管理员标识。"""
    return MeResponse(
        username=current_user.username,
        is_admin=current_user.is_admin,
    )


class RecycleBinProjectResponse(ProjectResponse):
    owner_id: Optional[int] = None
    owner_username: Optional[str] = None
    estimated_size_bytes: int = 0
    quick_history_bytes: int = 0
    quick_history_count: int = 0
    purge_block_reason: Optional[Literal["history_bytes", "history_rows"]] = None


@router.get("/admin/projects/recycle-bin", response_model=List[RecycleBinProjectResponse])
def list_recycle_bin(
    session: Session = Depends(get_session),
    current_user: User = Depends(require_admin),
):
    """管理员查看所有用户的回收站。"""
    from src.models.project import Project

    stmt = (
        select(Project, User.username)
        .outerjoin(User, User.id == Project.owner_id)
        .where(Project.deleted_at.is_not(None))
        .order_by(Project.deleted_at.desc(), Project.id.desc())
    )
    rows = session.execute(stmt).all()
    sizes = estimate_recycled_project_sizes(session)
    works = project_purge_service.measure_purge_work(session, [project.id for project, _username in rows])
    result: List[RecycleBinProjectResponse] = []
    for project, username in rows:
        work = works[project.id]
        result.append(
            RecycleBinProjectResponse(
                **ProjectResponse.model_validate(project).model_dump(),
                owner_id=project.owner_id,
                owner_username=username,
                estimated_size_bytes=sizes.get(project.id, 0),
                quick_history_bytes=work.stored_bytes,
                quick_history_count=work.snapshots + work.reviews + work.receipts,
                purge_block_reason=project_purge_service.purge_block_reason(work),
            )
        )
    return result


@router.post("/admin/projects/batch-delete", status_code=204)
def batch_delete_projects(
    data: ProjectBatchDeleteRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """批量软删除项目。"""
    from src.models.project import Project

    projects = session.scalars(select(Project).where(Project.id.in_(data.project_ids)).order_by(Project.id)).all()
    if len(projects) != len(data.project_ids):
        raise HTTPException(400, "project_ids 包含不存在的项目")
    invalid = [project.id for project in projects if project.deleted_at is not None]
    if invalid:
        raise HTTPException(400, "project_ids 包含已软删项目")

    now = datetime.now()
    for project in projects:
        project.deleted_at = now
    session.flush()


def _resolve_restore_name(session: Session, owner_id: int, base_name: str) -> str:
    existing_names = set(
        session.scalars(select(Project.name).where(Project.owner_id == owner_id, Project.deleted_at.is_(None))).all()
    )
    return first_free_name(
        f"{base_name} (恢复)",
        lambda index: f"{base_name} (恢复{index})",
        lambda candidate: candidate in existing_names,
        start=2,
    )


@router.post("/admin/projects/{project_id}/restore", response_model=ProjectResponse)
def restore_project(
    project_id: int,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """还原项目。"""
    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(404, "项目不存在")
    if project.deleted_at is None:
        raise HTTPException(400, "仅可恢复回收站中的项目")

    # 孤立项目（owner_id 为 NULL）恢复时跳过名称冲突检查和排序计算
    if project.owner_id is not None:
        existing_active_name = session.scalar(
            select(Project.id).where(
                Project.owner_id == project.owner_id,
                Project.deleted_at.is_(None),
                Project.name == project.name,
                Project.id != project.id,
            )
        )
        if existing_active_name is not None:
            project.name = _resolve_restore_name(session, project.owner_id, project.name)

        next_order = (
            session.scalar(
                select(func.max(Project.order_index)).where(
                    Project.owner_id == project.owner_id,
                    Project.deleted_at.is_(None),
                    Project.id != project.id,
                )
            )
            or 0
        ) + 1
        project.order_index = next_order

    project.deleted_at = None
    session.flush()
    return project


@router.delete("/admin/projects/{project_id}/hard-delete", status_code=204)
def hard_delete_project(
    project_id: int,
    session: Session = Depends(get_plain_session),
    _: User = Depends(require_admin),
):
    """彻底删除项目。"""
    from src.services.design_baseline_access_service import begin_snapshot
    from src.services.logo_storage_service import PROJECT_NAMESPACE, delete_file
    from src.services.project_purge_service import purge_project, reserve_project_history_purge
    from src.services.design_snapshot_service import SnapshotError

    project = session.get(Project, project_id)
    if not project:
        raise HTTPException(404, "项目不存在")
    if project.deleted_at is None:
        raise HTTPException(400, "仅可彻底删除回收站中的项目")

    # Reserve active history first; DB commit must succeed before any file cleanup.
    try:
        with reserve_project_history_purge(session, project_id, get_config()) as history_files:
            session.rollback()
            begin_snapshot(session, write=True)
            project = session.get(Project, project_id, populate_existing=True)
            if project is None:
                session.rollback()
                raise HTTPException(404, "项目不存在")
            if project.deleted_at is None:
                session.rollback()
                raise HTTPException(400, "仅可彻底删除回收站中的项目")
            work = project_purge_service.measure_purge_work(session, [project_id])[project_id]
            reason = project_purge_service.purge_block_reason(work)
            if reason is not None:
                session.rollback()
                if reason == "history_rows" and work.receipts > project_purge_service.PURGE_MAX_HISTORY_ROWS:
                    message = "该项目的恢复回执数量超过上限，清理快速历史无法解决"
                else:
                    message = "该项目的快速历史过大，需先清理快速历史后再彻底删除"
                raise SnapshotError(message, "PURGE_HISTORY_LIMIT", 409)
            logo_rel = purge_project(session, project)
            session.commit()
            history_files.cleanup_after_commit()
            if logo_rel:
                delete_file(PROJECT_NAMESPACE, logo_rel)
    except SnapshotError as exc:
        session.rollback()
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@router.post("/admin/projects/batch-copy")
def batch_copy_projects(
    data: BatchCopyRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """批量复制項目给其他用戶。"""
    target_user = session.get(User, data.target_user_id)
    if not target_user:
        raise HTTPException(404, "目标用户不存在")

    results = []
    for pid in data.project_ids:
        try:
            with session.begin_nested():
                cloned = ProjectCloneService.clone(pid, data.target_user_id, session)
                session.flush()
                results.append({"original_id": pid, "new_id": cloned.id, "status": "success"})
        except Exception as e:
            results.append({"original_id": pid, "status": "failed", "error": str(e)})
    return results


@router.post("/admin/projects/batch-move")
def batch_move_projects(
    data: BatchMoveRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """批量迁移項目所有者。"""
    target_user = session.get(User, data.target_user_id)
    if not target_user:
        raise HTTPException(404, "目标用户不存在")

    projects = session.scalars(select(Project).where(Project.id.in_(data.project_ids)).order_by(Project.id)).all()
    if len(projects) != len(data.project_ids):
        raise HTTPException(400, "project_ids 包含不存在的项目")
    invalid = [project.id for project in projects if project.deleted_at is not None]
    if invalid:
        raise HTTPException(400, "project_ids 包含已软删项目")

    next_order = (
        session.scalar(
            select(func.max(Project.order_index)).where(
                Project.owner_id == data.target_user_id,
                Project.deleted_at.is_(None),
            )
        )
        or 0
    )

    for offset, project in enumerate(projects, start=1):
        project.owner_id = data.target_user_id
        project.order_index = next_order + offset
    session.flush()
    return {"status": "success"}


# ── 回收站清理策略 ─────────────────────────────────────────


def _stats_response(session: Session, policy_values: dict) -> CleanupPolicyResponse:
    sizes = estimate_recycled_project_sizes(session)
    return CleanupPolicyResponse(
        interval_minutes=policy_values["interval_minutes"],
        min_retain_hours=policy_values["min_retain_hours"],
        age=CleanupRuleAge(**policy_values["age"]),
        size=CleanupRuleSize(**policy_values["size"]),
        total_estimated_size_bytes=sum(sizes.values()),
        recycled_project_count=len(sizes),
    )


@router.get("/admin/recycle-bin/cleanup-policy", response_model=CleanupPolicyResponse)
def get_cleanup_policy(
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """读取回收站清理策略及当前回收站统计。"""
    cfg = get_config()
    policy = cfg.recycle_bin
    return _stats_response(
        session,
        {
            "interval_minutes": policy.interval_minutes,
            "min_retain_hours": policy.min_retain_hours,
            "age": {
                "enabled": policy.age.enabled,
                "value": policy.age.value,
                "unit": policy.age.unit,
            },
            "size": {
                "enabled": policy.size.enabled,
                "value": policy.size.value,
                "unit": policy.size.unit,
            },
        },
    )


@router.put("/admin/recycle-bin/cleanup-policy", response_model=CleanupPolicyResponse)
def update_cleanup_policy(
    payload: CleanupPolicyUpdateRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """更新回收站清理策略并写入 config.yaml；下一轮循环自动生效。"""
    values = payload.model_dump(mode="json")
    update_config({"recycle_bin": values})
    session.expire_all()
    return _stats_response(session, values)


@router.post("/admin/recycle-bin/cleanup/preview", response_model=List[CleanupPreviewItem])
def preview_cleanup(
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """试运行清理策略：返回将被清理的项目列表，不执行删除。"""
    from src.services.project_size_service import estimate_project_sizes

    plan = build_cleanup_plan(session)
    targets = list(plan.all_target_ids)
    blocked = [pid for pid in plan.blocked_ids if pid not in targets]
    ids = targets + blocked
    if not ids:
        return []
    sizes = estimate_project_sizes(session, ids)
    # 取项目名与所有者
    rows = session.execute(
        select(Project, User.username).outerjoin(User, User.id == Project.owner_id).where(Project.id.in_(ids))
    ).all()
    info = {}
    for project, username in rows:
        info[project.id] = (project.name, username, project.deleted_at)
    result: List[CleanupPreviewItem] = []
    for pid in ids:
        name, owner_username, deleted_at = info.get(pid, ("?", None, None))
        if deleted_at is None:
            continue
        cleanup_deleted_at = deleted_at
        if hasattr(cleanup_deleted_at, "tzinfo") and cleanup_deleted_at.tzinfo is not None:
            cleanup_deleted_at = cleanup_deleted_at.replace(tzinfo=None)
        result.append(
            CleanupPreviewItem(
                id=pid,
                name=name,
                owner_username=owner_username,
                deleted_at=cleanup_deleted_at,
                estimated_size_bytes=sizes.get(pid, 0),
                matched_rules=plan.matched_rules_for(pid),
                purge_block_reason=plan.blocked_reasons.get(pid),
            )
        )
    return result


@router.get("/admin/users", response_model=List[UserListItem])
def list_users(
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """列出所有用户及其项目数。"""
    users = UserAdminService.list_users(session)
    return [
        UserListItem(
            id=u.id,
            username=u.username,
            project_count=u.project_count,
            has_password=u.has_password,
            is_admin=u.is_admin,
        )
        for u in users
    ]


@router.post("/admin/users", response_model=UserResponse, status_code=201)
def create_user(
    data: UserCreateRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """新增用户。"""
    try:
        user = UserAdminService.create_user(session, data.username, data.password)
        return user
    except ValueError as e:
        status = 409 if "已存在" in str(e) else 400
        raise HTTPException(status, str(e))


@router.patch("/admin/users/{user_id}", response_model=UserResponse)
def rename_user(
    user_id: int,
    data: UserRenameRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """修改用户名。"""
    try:
        user = UserAdminService.rename_user(session, user_id, data.username)
        return user
    except ValueError as e:
        status = 409 if "已存在" in str(e) else 400
        raise HTTPException(status, str(e))


@router.put("/admin/users/{user_id}/password", status_code=204)
def reset_user_password(
    user_id: int,
    data: UserPasswordResetRequest,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """重置用户密码。"""
    try:
        UserAdminService.reset_password(session, user_id, data.password)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/admin/users/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    session: Session = Depends(get_session),
    _: User = Depends(require_admin),
):
    """删除用户（有项目时拒绝）。"""
    try:
        UserAdminService.delete_user(session, user_id)
    except ValueError as e:
        status = 409 if "项目" in str(e) else 400
        raise HTTPException(status, str(e))
