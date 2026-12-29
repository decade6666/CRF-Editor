"""项目彻底删除服务：ORM 级联删除，供回收站操作与定时清理共用。

Logo 文件不在这里删：purge_project 只返回 Logo 相对文件名，调用方在数据库
提交成功后经 logo_storage_service.delete_file(PROJECT_NAMESPACE, ...) 清理。
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, Literal, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from src.config import AppConfig
from src.models.codelist import CodeList
from src.models.design_baseline import DesignBaseline
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignRestoreRequest
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.project import Project
from src.models.visit import Visit
from src.services import design_baseline_storage_service as history_storage
from src.services.design_baseline_state_service import project_history_removal

PURGE_MAX_HISTORY_BYTES = 256 * 1024 * 1024
PURGE_MAX_HISTORY_ROWS = 5_000
PurgeBlockReason = Literal["history_bytes", "history_rows"]


@dataclass(frozen=True)
class PurgeWork:
    stored_bytes: int
    snapshots: int
    reviews: int
    receipts: int


def measure_purge_work(session: Session, project_ids: Sequence[int]) -> Dict[int, PurgeWork]:
    """Grouped metadata counts only; never reads snapshot payloads."""
    ids = list(dict.fromkeys(int(project_id) for project_id in project_ids))
    if not ids:
        return {}
    totals: Dict[int, list[int]] = {project_id: [0, 0, 0, 0] for project_id in ids}
    snapshots = DesignQuickSnapshot.__table__
    for project_id, count, stored in session.execute(
        select(snapshots.c.project_id, func.count(), func.coalesce(func.sum(snapshots.c.stored_bytes), 0))
        .where(snapshots.c.project_id.in_(ids))
        .group_by(snapshots.c.project_id)
    ):
        if project_id in totals:
            totals[project_id][0] = int(stored)
            totals[project_id][1] = int(count)
    reviews = DesignQuickReview.__table__
    for project_id, count in session.execute(
        select(reviews.c.project_id, func.count()).where(reviews.c.project_id.in_(ids)).group_by(reviews.c.project_id)
    ):
        if project_id in totals:
            totals[project_id][2] = int(count)
    receipts = DesignRestoreRequest.__table__
    for project_id, count in session.execute(
        select(receipts.c.project_id, func.count())
        .where(receipts.c.project_id.in_(ids))
        .group_by(receipts.c.project_id)
    ):
        if project_id in totals:
            totals[project_id][3] = int(count)
    return {project_id: PurgeWork(*values) for project_id, values in totals.items()}


def purge_block_reason(work: PurgeWork) -> Optional[PurgeBlockReason]:
    if work.stored_bytes > PURGE_MAX_HISTORY_BYTES:
        return "history_bytes"
    if work.snapshots + work.reviews + work.receipts > PURGE_MAX_HISTORY_ROWS:
        return "history_rows"
    return None


@dataclass(frozen=True)
class HistoryPurgeFiles:
    root: Path | None
    keys: tuple[str, ...]

    def cleanup_after_commit(self) -> None:
        if self.root is not None:
            for key in self.keys:
                history_storage.cleanup_published(self.root, key)


@contextmanager
def reserve_project_history_purge(session: Session, project_id: int, config: AppConfig) -> Iterator[HistoryPurgeFiles]:
    """Reserve live history only, across DB deletion/commit/post-commit cleanup."""
    with project_history_removal(project_id), ExitStack() as leases:
        keys = tuple(
            session.scalars(select(DesignBaseline.storage_key).where(DesignBaseline.project_id == project_id)).all()
        )
        root = history_storage.history_root(config) if keys else None
        for key in keys:
            leases.enter_context(history_storage.history_removal(root, key))
        yield HistoryPurgeFiles(root, keys)


def _load_design_graph(session: Session, project: Project) -> None:
    """批量载入 ORM 级联要删除的全部子对象；逐字段惰性加载会按字段数延长写锁。"""
    session.execute(
        select(Project)
        .where(Project.id == project.id)
        .options(
            selectinload(Project.forms).options(selectinload(Form.fields), selectinload(Form.form_fields)),
            selectinload(Project.field_definitions).selectinload(FieldDefinition.form_fields),
            selectinload(Project.codelists).selectinload(CodeList.options),
            selectinload(Project.visits).selectinload(Visit.visit_forms),
            selectinload(Project.units),
        )
        .execution_options(populate_existing=True)
    ).scalar_one()


def purge_project(session: Session, project: Project) -> Optional[str]:
    """彻底删除项目及其关联数据图，返回待删除的 Logo 相对文件名（无 Logo 为 None）。

    调用方保证 project 已存在于回收站中（deleted_at 非空）。
    本函数只做数据库删除（delete + flush），不碰文件系统：调用方必须在
    session.commit() 成功之后调用 logo_storage_service.delete_file()——否则提交
    失败时项目会回到回收站，而 Logo 文件已经丢失。
    """
    logo_rel = project.company_logo_path or None
    _load_design_graph(session, project)
    session.delete(project)
    session.flush()
    return logo_rel
