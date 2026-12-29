"""C6 S3a-2 restore preview: a read-phase plan and full diff, then one short review pin.

Transactions (contract "C6 S3a Restore Plan and Preview"): under the project history lease and
the C6 heavy slot, one coherent read ``BEGIN`` authorizes and derives every input, the C3 diff
runs with no transaction open, and a short ``BEGIN IMMEDIATE`` reauthorizes, rechecks the
bound inputs and inserts the only write: one review row (plus bounded review bookkeeping).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import Response
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from src.models.agent_access import AgentOperation
from src.models.design_baseline import DesignBaseline
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot
from src.models.project import Project
from src.services import design_comparison_service as comparison
from src.services import design_baseline_state_service as baseline_state
from src.services.design_baseline_access_service import AdminArchiveScope, begin_snapshot
from src.services.design_history_reader import make_captured_record
from src.services.design_quick_capture_service import is_sqlite_busy
from src.services.design_quick_reader import decode_stored_quick_design
from src.services.design_quick_safety_service import require_configured
from src.services.design_restore_plan import (
    DESIGN_TABLES,
    PROPOSAL_RETIREMENT,
    RESTORE_CONTRACT_VERSION,
    RestorePlan,
    build_restore_plan,
)
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import FrozenProjectDesign, SnapshotError, capture_project_design

logger = logging.getLogger(__name__)

REVIEW_SECONDS = 600
MAX_RETIRABLE_PROPOSALS = 5000
MAX_LIVE_REVIEWS = 100
EXPIRED_REVIEW_BATCH = 100
QUICK_ORIGINS = ("scheduled", "restore_protection")
EXCLUSIONS = (
    "list_position",
    "logo_and_files",
    "owner_and_lifecycle",
    "browser_local_layout_and_drafts",
    "online_state",
)
_QUICK_ID = re.compile(r"[0-9a-f]{32}")
# Same lengths as a real review, so the whole-DTO bound is checked before anything is pinned.
_REVIEW_PLACEHOLDER = {"id": "0" * 32, "token": "0" * 64, "expires_at": "0000-00-00T00:00:00.000000Z"}


@dataclass(frozen=True)
class ReviewBinding:
    """Everything the pin writer rechecks and binds; no design payloads."""

    project_id: int
    owner_id: int | None
    target_id: str
    target_origin: str
    target_hash: str
    source_revision: str
    current_hash: str
    result_hash: str
    contract_hash: str
    proposal_ids: tuple[int, ...]


@dataclass(frozen=True)
class _Reviewed:
    binding: ReviewBinding
    target: dict[str, Any]
    current: FrozenProjectDesign
    plan: RestorePlan
    advisories: tuple[str, ...]


def _utc(value: datetime) -> str:
    return value.isoformat(timespec="microseconds") + "Z"


def _not_found() -> SnapshotError:
    return SnapshotError("快速快照不存在或不属于本项目", "QUICK_SNAPSHOT_NOT_FOUND", 404)


def _stale() -> SnapshotError:
    return SnapshotError(
        "预览期间项目设计、负责人、目标快照或 Agent 提案已变化，请重新预览", "RESTORE_REVIEW_STALE", 409
    )


def _writer_busy() -> SnapshotError:
    return SnapshotError("项目正在写入，请稍后重新预览恢复", "BASELINE_BUSY", 409)


def _review_failed() -> SnapshotError:
    return SnapshotError("恢复审阅结果未确认，未返回审阅凭据；请重新预览，不要自动重试", "RESTORE_REVIEW_FAILED", 500)


def resolve_quick_target(session: Session, project_id: int, snapshot_id: str) -> DesignQuickSnapshot:
    """Only a same-project quick row is a target; a non-quick reference never reaches SQL."""
    if _QUICK_ID.fullmatch(snapshot_id) is None:
        raise _not_found()
    row = session.scalars(
        select(DesignQuickSnapshot).where(
            DesignQuickSnapshot.project_id == project_id,
            DesignQuickSnapshot.id == snapshot_id,
            DesignQuickSnapshot.origin.in_(QUICK_ORIGINS),
        )
    ).one_or_none()
    formal = session.scalar(
        select(DesignBaseline.id).where(DesignBaseline.project_id == project_id, DesignBaseline.id == snapshot_id)
    )
    if row is not None and formal is not None:
        raise SnapshotError("历史记录标识冲突，无法安全恢复", "BASELINE_INTEGRITY_FAILED", 500)
    if row is None:
        raise _not_found()
    return row


def retirement_clauses() -> list[Any]:
    """The SQL form of the plan module's single retirement descriptor (also used by S3b-1 retirement)."""
    clauses = []
    for name, expected in PROPOSAL_RETIREMENT.items():
        column = AgentOperation.__table__.c[name]
        if expected is None:
            clauses.append(column.is_(None))
        elif isinstance(expected, tuple):
            clauses.append(column.in_(expected))
        else:
            clauses.append(column == expected)
    return clauses


def retirable_proposal_ids(session: Session, project_id: int) -> tuple[int, ...]:
    """Expired rows and done previews included; more than 5000 is refused, never truncated."""
    ids = tuple(
        session.scalars(
            select(AgentOperation.id)
            .where(AgentOperation.project_id == project_id, *retirement_clauses())
            .order_by(AgentOperation.id)
            .limit(MAX_RETIRABLE_PROPOSALS + 1)
        )
    )
    if len(ids) > MAX_RETIRABLE_PROPOSALS:
        raise SnapshotError(
            "待失效的 Agent 共享定义变更提案超过 5000 条，不能预览恢复", "RESTORE_PROPOSAL_LIMIT_EXCEEDED", 413
        )
    return ids


def proposal_set_digest(ids: Sequence[int]) -> str:
    return hashlib.sha256(json.dumps(sorted(ids), separators=(",", ":")).encode("ascii")).hexdigest()


def _advisories(session: Session, project_id: int, planned: FrozenProjectDesign) -> tuple[str, ...]:
    name = planned.to_dict()["project"]["name"]
    duplicate = session.scalar(
        select(Project.id).where(Project.id != project_id, Project.name == name, Project.deleted_at.is_(None)).limit(1)
    )
    return ("duplicate_project_name",) if duplicate is not None else ()


def _read_phase(scope: AdminArchiveScope, snapshot_id: str, response: Response | None) -> _Reviewed:
    """One coherent read snapshot authorizes and derives every input; it always rolls back."""
    session, project_id = scope.session, scope.project_id
    begin_snapshot(session, write=False)
    try:
        project = scope.authorize(response=response)
        # H2: valid configured accounting is required before expensive target/plan work.
        require_configured(session)
        row = resolve_quick_target(session, project_id, snapshot_id)
        proposal_ids = retirable_proposal_ids(session, project_id)
        target = decode_stored_quick_design(row, project_id)
        current = capture_project_design(session, project_id)
        revision = read_design_revision(session, project_id)
        plan = build_restore_plan(session, current=current, target=target)
        advisories = _advisories(session, project_id, plan.planned)
        binding = ReviewBinding(
            project_id=project_id,
            owner_id=project.owner_id,
            target_id=row.id,
            target_origin=row.origin,
            target_hash=row.content_hash,
            source_revision=revision,
            current_hash=current.content_hash,
            result_hash=plan.logical_result_hash,
            contract_hash=plan.contract_digest,
            proposal_ids=proposal_ids,
        )
        metadata = {
            "id": row.id,
            "origin": row.origin,
            "capture_seq": row.capture_seq,
            "created_at": _utc(row.created_at),
            "source_revision": row.source_revision,
            "content_hash": row.content_hash,
        }
        return _Reviewed(binding, metadata, current, plan, advisories)
    finally:
        session.rollback()


def _comparison_view(current: FrozenProjectDesign, planned: FrozenProjectDesign) -> dict[str, Any]:
    """C3 current -> planned; record metadata, the display hash and the data-snapshot warning drop out."""
    records = [
        make_captured_record(
            design,
            record_id=record_id,
            label=label,
            created_at="",
            kind="data_only",
            origin="scheduled",
            storage_source="live_history",
        )
        for design, record_id, label in ((current, "c6-current", "当前设计"), (planned, "c6-planned", "恢复后设计"))
    ]
    result = comparison.compare_design_records(*records)
    return {
        "roles": {"before": "current", "after": "planned"},
        "summary": result.summary.model_dump(),
        "overall_summary": result.overall_summary.model_dump(),
        "changes": [item.model_dump() for item in result.changes],
        "forms": [group.model_dump() for group in result.forms],
        "warnings": [warning for warning in result.warnings if warning != comparison.UNAVAILABLE_WARNING],
    }


def _preview_view(reviewed: _Reviewed) -> dict[str, Any]:
    """The whole DTO counts against the C3 item and byte limits; nothing is ever truncated."""
    plan = reviewed.plan
    view = _comparison_view(reviewed.current, plan.planned)
    rebound = [{"table": table, "key": key} for table in DESIGN_TABLES for key in sorted(plan.tables[table].rebound)]
    if len(view["changes"]) + len(rebound) > comparison.MAX_CHANGE_ITEMS:
        raise comparison._limit_error()
    tables = [
        {
            "table": table,
            "survivors": len(plan.tables[table].survivors),
            "targets": len(plan.tables[table].targets),
            "obsolete": len(plan.tables[table].obsolete),
            "rebound": len(plan.tables[table].rebound),
        }
        for table in DESIGN_TABLES
    ]
    preview = {
        "restore_contract_version": RESTORE_CONTRACT_VERSION,
        "project_id": reviewed.binding.project_id,
        "target": reviewed.target,
        "logical_result_hash": plan.logical_result_hash,
        "tables": tables,
        "rebound": rebound,
        "retirement_count": len(reviewed.binding.proposal_ids),
        "exclusions": list(EXCLUSIONS),
        "advisories": list(reviewed.advisories),
        "comparison": view,
    }
    comparison.bounded_comparison_json({**preview, "review": _REVIEW_PLACEHOLDER})
    return preview


def begin_writer(session: Session, busy: Callable[[], SnapshotError]) -> None:
    """SQLite busy at BEGIN IMMEDIATE is a write-free retryable refusal; any other failure propagates."""
    try:
        begin_snapshot(session, write=True)
        return
    except DBAPIError as exc:
        if not is_sqlite_busy(exc):
            raise
    session.rollback()
    raise busy()


def _recheck(session: Session, binding: ReviewBinding, owner_id: int | None) -> None:
    """Any drift since the read phase is a hard refusal, never a warning."""
    quick = DesignQuickSnapshot.__table__
    target = session.execute(
        select(quick.c.origin, quick.c.content_hash).where(
            quick.c.project_id == binding.project_id, quick.c.id == binding.target_id
        )
    ).one_or_none()
    if (
        owner_id != binding.owner_id
        or target is None
        or tuple(target) != (binding.target_origin, binding.target_hash)
        or read_design_revision(session, binding.project_id) != binding.source_revision
        or retirable_proposal_ids(session, binding.project_id) != binding.proposal_ids
    ):
        raise _stale()


def _make_room(session: Session, project_id: int, actor_user_id: int) -> None:
    """Supersede the actor's live review, enforce the per-project cap, sweep a bounded expired batch."""
    review = DesignQuickReview.__table__
    live = (review.c.consumed_at.is_(None), review.c.expires_at > func.current_timestamp())
    session.execute(
        delete(review).where(review.c.project_id == project_id, review.c.actor_user_id == actor_user_id, *live)
    )
    remaining = session.scalar(select(func.count()).select_from(review).where(review.c.project_id == project_id, *live))
    if remaining >= MAX_LIVE_REVIEWS:
        raise SnapshotError("本项目同时有效的恢复审阅过多，请稍后再预览", "RESTORE_REVIEW_LIMIT_EXCEEDED", 409)
    expired = (
        select(review.c.id)
        .where(review.c.project_id == project_id, review.c.expires_at <= func.current_timestamp())
        .order_by(review.c.expires_at, review.c.id)
        .limit(EXPIRED_REVIEW_BATCH)
    )
    session.execute(delete(review).where(review.c.id.in_(expired)))


def _pin(session: Session, actor_user_id: int, binding: ReviewBinding) -> dict[str, str]:
    """Insert and commit one review; the caller returns it only because the commit was confirmed."""
    review_id, token, created_at = uuid4().hex, secrets.token_hex(32), datetime.utcnow()
    expires_at = created_at + timedelta(seconds=REVIEW_SECONDS)
    session.execute(
        insert(DesignQuickReview.__table__).values(
            id=review_id,
            project_id=binding.project_id,
            actor_user_id=actor_user_id,
            owner_id=binding.owner_id,
            target_id=binding.target_id,
            token_hash=hashlib.sha256(token.encode("ascii")).hexdigest(),
            target_hash=binding.target_hash,
            source_revision=binding.source_revision,
            current_hash=binding.current_hash,
            result_hash=binding.result_hash,
            contract_hash=binding.contract_hash,
            proposal_digest=proposal_set_digest(binding.proposal_ids),
            proposal_count=len(binding.proposal_ids),
            created_at=created_at,
            expires_at=expires_at,
            consumed_at=None,
        )
    )
    session.commit()
    return {"id": review_id, "token": token, "expires_at": _utc(expires_at)}


def _publish(scope: AdminArchiveScope, binding: ReviewBinding, response: Response | None) -> dict[str, str]:
    """The only write: one review row whose token is returned once, only after a confirmed commit."""
    session = scope.session
    begin_writer(session, _writer_busy)
    review: dict[str, str] | None = None
    failure = None
    try:
        project = scope.authorize(response=response)
        _recheck(session, binding, project.owner_id)
        # H2: the pin writer refuses a ledger that became NULL/damaged since the read phase.
        require_configured(session)
        _make_room(session, binding.project_id, scope.user_id)
        review = _pin(session, scope.user_id, binding)
    except DBAPIError as exc:
        failure = type(exc).__name__
    finally:
        if session.in_transaction():
            session.rollback()
    if review is None:
        logger.error("Restore review unconfirmed project_id=%s exception=%s", binding.project_id, failure)
        raise _review_failed()
    logger.info(
        "Restore review pinned project_id=%s review_id=%s target_id=%s actor_user_id=%s",
        binding.project_id,
        review["id"],
        binding.target_id,
        scope.user_id,
    )
    return review


def preview_restore(scope: AdminArchiveScope, snapshot_id: str, *, response: Response | None = None) -> dict[str, Any]:
    """Current-admin preview of one quick target; slot then lease, lease released first on every path."""
    assert scope.project_id is not None
    with (
        baseline_state.c6_heavy_slot(wait_seconds=baseline_state.MANUAL_SLOT_WAIT_SECONDS),
        baseline_state.project_history_access(scope.project_id),
    ):
        reviewed = _read_phase(scope, snapshot_id, response)
        preview = _preview_view(reviewed)
        review = _publish(scope, reviewed.binding, response)
    return {**preview, "review": review}
