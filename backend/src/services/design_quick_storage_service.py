"""Policy-free quick-history DML components; callers own admission and commit."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import NamedTuple
from uuid import uuid4

from sqlalchemy import Connection, delete, insert, select
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickSnapshot, DesignQuickStatus
from src.services.design_quick_codec import EncodedQuickDesign, _validate_record
from src.services.design_snapshot_service import SnapshotError

MAX_DELETE_ROWS = 500
MAX_DELETE_BYTES = 64 * 1024 * 1024
_MAX_SEQUENCE = 2**63 - 1


@dataclass(frozen=True)
class QuickSnapshotIdentity:
    id: str
    capture_seq: int


@dataclass(frozen=True)
class QuickDeletionCandidate:
    id: str
    capture_seq: int
    stored_bytes: int


class QuickDeletionResult(NamedTuple):
    rows: int
    stored_bytes: int


def _limit() -> SnapshotError:
    return SnapshotError("快速历史操作超出处理上限，未删除任何记录", "SNAPSHOT_LIMIT_EXCEEDED", 413)


def _writer_connection(session: Session) -> Connection:
    connection = session.connection()
    if connection.dialect.name != "sqlite" or not connection.connection.driver_connection.in_transaction:
        raise RuntimeError("快速历史写入需要调用方先建立物理事务")
    return connection


def insert_quick_snapshot(
    session: Session,
    project_id: int,
    encoded: EncodedQuickDesign,
    origin: str,
    *,
    source_revision: str,
    creator_user_id: int | None = None,
    creator_name: str = "system",
    label: str = "自动快照",
    remark: str = "",
    created_at: datetime | None = None,
) -> QuickSnapshotIdentity:
    """Store a codec-prepared immutable value; no capture, eligibility or deep decode."""
    _validate_record(encoded)
    connection = _writer_connection(session)
    status = DesignQuickStatus.__table__
    highwater = connection.scalar(select(status.c.last_capture_seq).where(status.c.project_id == project_id))
    if highwater is None:
        connection.execute(
            insert(status).values(key=f"project:{project_id}", project_id=project_id, last_capture_seq=0)
        )
        highwater = 0
    if highwater >= _MAX_SEQUENCE:
        raise _limit()
    identity = QuickSnapshotIdentity(uuid4().hex, highwater + 1)
    connection.execute(
        insert(DesignQuickSnapshot.__table__).values(
            **asdict(encoded),
            id=identity.id,
            project_id=project_id,
            capture_seq=identity.capture_seq,
            origin=origin,
            source_revision=source_revision,
            creator_user_id=creator_user_id,
            creator_name=creator_name,
            label=label,
            remark=remark,
            created_at=created_at if created_at is not None else datetime.utcnow(),
        )
    )
    return identity


def take_deletion_batch(rows_in_seq_order: Iterable[QuickDeletionCandidate]) -> tuple[QuickDeletionCandidate, ...]:
    """Stop at either frozen budget; do not skip a large row to take later ones."""
    chosen = []
    stored_bytes = 0
    for row in rows_in_seq_order:
        if len(chosen) >= MAX_DELETE_ROWS or stored_bytes + row.stored_bytes > MAX_DELETE_BYTES:
            break
        chosen.append(row)
        stored_bytes += row.stored_bytes
    return tuple(chosen)


def delete_quick_snapshots(session: Session, project_id: int, ids: Sequence[str]) -> QuickDeletionResult:
    """Delete an exact bounded set, never choose retention eligibility or commit."""
    if len(ids) > MAX_DELETE_ROWS:
        raise _limit()
    if not ids:
        return QuickDeletionResult(0, 0)
    connection = _writer_connection(session)
    table = DesignQuickSnapshot.__table__
    selected = connection.execute(
        select(table.c.id, table.c.stored_bytes).where(table.c.project_id == project_id, table.c.id.in_(ids))
    ).all()
    if len(selected) != len(set(ids)):
        raise SnapshotError("快速快照不存在或不属于本项目", "SNAPSHOT_NOT_FOUND", 404)
    stored_bytes = sum(row.stored_bytes for row in selected)
    if stored_bytes > MAX_DELETE_BYTES:
        raise _limit()
    result = connection.execute(delete(table).where(table.c.project_id == project_id, table.c.id.in_(ids)))
    return QuickDeletionResult(result.rowcount, stored_bytes)
