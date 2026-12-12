"""Protected S1b readers: metadata lists, validated designs and truthful status."""

from __future__ import annotations

from dataclasses import fields
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Select, case, func, literal, select
from sqlalchemy.orm import Session, defer

from src.schemas.design_comparison import ComparisonQuery, ComparisonResult
from src.models.design_baseline import DesignBaseline
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignQuickStatus
from src.models.project import Project
from src.models.user import User
from src.services import design_baseline_access_service as access
from src.services.design_quick_safety_service import (
    SAFETY_UNCONFIGURED,
    UNAVAILABLE,
    read_safety_state,
)
from src.services.design_history_reader import (
    CapturedDesignRecord,
    LiveBaselineReader,
    compare_history_records,
    make_captured_record,
)
from src.services.design_quick_codec import EncodedQuickDesign, decode_quick_design
from src.services.design_quick_retention import RetentionPlan, RetentionRow, age_cutoff, plan_quick_retention
from src.services.design_restore_receipt_service import protection_receipt
from src.services.design_snapshot_service import FrozenProjectDesign, SnapshotError, describe_history

_ORIGINS = ("scheduled", "restore_protection")
_QUICK_METADATA = (
    "id",
    "project_id",
    "capture_seq",
    "source_revision",
    "creator_user_id",
    "creator_name",
    "label",
    "remark",
    "kind",
    "origin",
    "storage_source",
    "codec",
    "snapshot_schema",
    "restorable_version",
    "stored_bytes",
    "expanded_bytes",
    "content_hash",
    "restorable_hash",
)


def _utc(value: datetime | None) -> str | None:
    return value.isoformat(timespec="microseconds") + "Z" if value is not None else None


def policy_view(scope: access.AdminArchiveScope) -> dict[str, Any]:
    return {**scope.config.design_history.quick.model_dump(), "interval_seconds": 300}


def _summary(row: DesignQuickSnapshot) -> dict[str, Any]:
    return {
        **{name: getattr(row, name) for name in _QUICK_METADATA},
        "created_at": _utc(row.created_at),
        "capabilities": describe_history(row.kind, row.origin, row.storage_source, []),
    }


def decode_stored_quick_design(row: DesignQuickSnapshot, project_id: int) -> FrozenProjectDesign:
    """Shared stored-row verification; any SnapshotError means the row is unusable."""
    encoded = EncodedQuickDesign(**{field.name: getattr(row, field.name) for field in fields(EncodedQuickDesign)})
    design = decode_quick_design(encoded)
    if design.project_id != project_id or row.project_id != project_id:
        raise SnapshotError("快速快照内容损坏，未读取任何设计")
    return design


def _collision() -> SnapshotError:
    return SnapshotError("历史记录标识冲突，无法安全读取", "BASELINE_INTEGRITY_FAILED", 500)


class ComposedHistoryReader:
    """Caller owns current-admin authorization, shared lease and coherent read BEGIN."""

    def __init__(self, scope: access.AdminArchiveScope) -> None:
        assert scope.project_id is not None
        self.scope = scope
        self.project_id = scope.project_id

    def _kind(self, record_id: str, *, comparison: bool) -> str:
        session = self.scope.session
        formal = session.scalar(
            select(DesignBaseline.id).where(
                DesignBaseline.project_id == self.project_id, DesignBaseline.id == record_id
            )
        )
        quick = session.scalar(
            select(DesignQuickSnapshot.id).where(
                DesignQuickSnapshot.project_id == self.project_id, DesignQuickSnapshot.id == record_id
            )
        )
        if formal is not None and quick is not None:
            raise _collision()
        if formal is not None:
            return "formal_pair"
        if quick is not None:
            return "data_only"
        if comparison:
            raise SnapshotError("历史记录不存在或不属于此项目", "COMPARISON_RECORD_NOT_FOUND", 404)
        raise HTTPException(404, "历史记录不存在")

    def _quick(self, record_id: str) -> DesignQuickSnapshot:
        return self.scope.session.scalars(
            select(DesignQuickSnapshot).where(
                DesignQuickSnapshot.project_id == self.project_id, DesignQuickSnapshot.id == record_id
            )
        ).one()

    def read(self, record_id: str) -> CapturedDesignRecord:
        if self._kind(record_id, comparison=True) == "formal_pair":
            return LiveBaselineReader(self.scope).read(record_id)
        row = self._quick(record_id)
        return make_captured_record(
            decode_stored_quick_design(row, self.project_id),
            record_id=row.id,
            label=row.label,
            created_at=_utc(row.created_at),
            kind=row.kind,
            origin=row.origin,
            storage_source=row.storage_source,
        )

    def detail(self, record_id: str) -> dict[str, Any]:
        if self._kind(record_id, comparison=False) == "formal_pair":
            return access.baseline_detail(self.scope, record_id)
        row = self._quick(record_id)
        design = decode_stored_quick_design(row, self.project_id)
        receipt = protection_receipt(self.scope.session, self.project_id, row.id)
        return {**_summary(row), "snapshot": design.to_dict(), "restore_receipt": receipt}

    def list(self, limit: int, offset: int) -> dict[str, Any]:
        session = self.scope.session
        collision = session.scalar(
            select(DesignQuickSnapshot.id)
            .join(DesignBaseline, DesignBaseline.id == DesignQuickSnapshot.id)
            .where(DesignQuickSnapshot.project_id == self.project_id, DesignBaseline.project_id == self.project_id)
            .limit(1)
        )
        if collision is not None:
            raise _collision()
        formal = select(DesignBaseline).where(DesignBaseline.project_id == self.project_id)
        quick = select(DesignQuickSnapshot).where(DesignQuickSnapshot.project_id == self.project_id)
        formal_total = session.scalar(
            select(func.count()).select_from(DesignBaseline).where(DesignBaseline.project_id == self.project_id)
        )
        quick_total = session.scalar(
            select(func.count())
            .select_from(DesignQuickSnapshot)
            .where(DesignQuickSnapshot.project_id == self.project_id)
        )
        rows = session.scalars(
            formal.options(
                defer(DesignBaseline.snapshot_json, raiseload=True), defer(DesignBaseline.layout_json, raiseload=True)
            )
            .order_by(DesignBaseline.created_at.desc(), DesignBaseline.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        items = [access.baseline_summary(session, row) for row in rows]
        remaining = limit - len(items)
        if remaining:
            rows = session.scalars(
                quick.options(defer(DesignQuickSnapshot.payload, raiseload=True))
                .order_by(DesignQuickSnapshot.capture_seq.desc())
                .limit(remaining)
                .offset(max(0, offset - formal_total))
            ).all()
            items.extend(_summary(row) for row in rows)
        return {
            "items": items,
            "total": formal_total + quick_total,
            "formal_total": formal_total,
            "quick_total": quick_total,
            "limit": limit,
            "offset": offset,
        }


def compare_history(scope: access.AdminArchiveScope, query: ComparisonQuery) -> ComparisonResult:
    result = compare_history_records(
        ComposedHistoryReader(scope),
        query.before_id,
        query.after_id,
        project_id=scope.project_id,
        form_id=query.form_id,
        category=query.category,
    )
    if query.result_hash is not None and query.result_hash != result.result_hash:
        raise SnapshotError("比较结果或契约已变化，请重新查看", "COMPARISON_RESULT_CHANGED", 409)
    return result


def _past_age_expression(cutoff: datetime | None) -> Any:
    return case((DesignQuickSnapshot.created_at < cutoff, 1), else_=0) if cutoff is not None else literal(0)


def _statistics(scope: access.AdminArchiveScope, ids: list[int], now: datetime) -> dict[int, dict[str, dict[str, Any]]]:
    policy = scope.config.design_history.quick
    cutoff = age_cutoff(policy, now)
    expired = _past_age_expression(cutoff)
    result = {
        project_id: {
            origin: {
                "count": 0,
                "stored_bytes": 0,
                "expanded_bytes": 0,
                "past_age_count": 0 if policy.age.enabled else None,
            }
            for origin in _ORIGINS
        }
        for project_id in ids
    }
    statement = (
        select(
            DesignQuickSnapshot.project_id,
            DesignQuickSnapshot.origin,
            func.count().label("row_count"),
            func.sum(DesignQuickSnapshot.stored_bytes).label("stored"),
            func.sum(DesignQuickSnapshot.expanded_bytes).label("expanded"),
            func.sum(expired).label("past_age"),
        )
        .where(DesignQuickSnapshot.project_id.in_(ids))
        .group_by(DesignQuickSnapshot.project_id, DesignQuickSnapshot.origin)
    )
    for row in scope.session.execute(statement).mappings():
        result[row["project_id"]][row["origin"]] = {
            "count": row["row_count"],
            "stored_bytes": row["stored"],
            "expanded_bytes": row["expanded"],
            "past_age_count": row["past_age"] if policy.age.enabled else None,
        }
    return result


def project_lifecycle_query(project_id: int) -> Select[Any]:
    """Owner existence comes from the join; a dangling owner_id is unowned."""
    return (
        select(Project.id, Project.owner_id, Project.deleted_at, User.id.label("owner_exists"))
        .outerjoin(User, User.id == Project.owner_id)
        .where(Project.id == project_id)
    )


def project_lifecycle(project: Any) -> str:
    if project.deleted_at is not None:
        return "recycled"
    return "active" if project.owner_exists is not None else "unowned"


def _project_status(
    project: Any, status: DesignQuickStatus | None, origins: dict[str, Any], pins: int
) -> dict[str, Any]:
    return {
        "project_id": project.id,
        "project_name": project.name,
        "lifecycle": project_lifecycle(project),
        "recorded": status is not None,
        **{
            name: getattr(status, name, None)
            for name in (
                "last_capture_seq",
                "last_checked_revision",
                "capture_status",
                "cleanup_status",
                "cleanup_reason",
            )
        },
        "checked_at": _utc(status.checked_at) if status else None,
        "last_captured_at": _utc(status.last_captured_at) if status else None,
        "active_pins": pins,
        "origins": origins,
    }


def history_status(scope: access.AdminArchiveScope, limit: int, offset: int, *, automatic: bool) -> dict[str, Any]:
    """``automatic`` is the caller's live loop state; a recorded round may predate this process."""
    session = scope.session
    ids_with_history = (
        select(DesignQuickSnapshot.project_id)
        .union(select(DesignQuickStatus.project_id).where(DesignQuickStatus.project_id.is_not(None)))
        .subquery()
    )
    projects = (
        select(Project.id, Project.name, Project.deleted_at, User.id.label("owner_exists"))
        .outerjoin(User, User.id == Project.owner_id)
        .where(Project.id.in_(select(ids_with_history.c.project_id)))
    )
    total = session.scalar(select(func.count()).select_from(projects.subquery()))
    rows = session.execute(projects.order_by(Project.id).limit(limit).offset(offset)).all()
    ids = [row.id for row in rows]
    statuses = {
        row.project_id: row
        for row in session.scalars(select(DesignQuickStatus).where(DesignQuickStatus.project_id.in_(ids)))
    }
    pins = dict(
        session.execute(
            select(DesignQuickReview.project_id, func.count())
            .where(
                DesignQuickReview.project_id.in_(ids),
                DesignQuickReview.consumed_at.is_(None),
                DesignQuickReview.expires_at > func.current_timestamp(),
            )
            .group_by(DesignQuickReview.project_id)
        ).all()
    )
    statistics = _statistics(scope, ids, datetime.utcnow())
    round_row = session.get(DesignQuickStatus, "round")
    return {
        "automatic_capture_available": automatic,
        "round": {
            "recorded": round_row is not None,
            "status": round_row.round_status if round_row else None,
            "checked_at": _utc(round_row.checked_at) if round_row else None,
        },
        "policy": policy_view(scope),
        "items": [_project_status(row, statuses.get(row.id), statistics[row.id], pins.get(row.id, 0)) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def retention_rows(session: Session, project_id: int, cutoff: datetime | None) -> tuple[RetentionRow, ...]:
    """Metadata only, ordered by capture_seq; age truth is the SQL `created_at < cutoff`."""
    statement = (
        select(
            DesignQuickSnapshot.id,
            DesignQuickSnapshot.capture_seq,
            DesignQuickSnapshot.origin,
            DesignQuickSnapshot.stored_bytes,
            DesignQuickSnapshot.expanded_bytes,
            _past_age_expression(cutoff).label("past_age"),
        )
        .where(DesignQuickSnapshot.project_id == project_id)
        .order_by(DesignQuickSnapshot.capture_seq)
    )
    return tuple(RetentionRow(*row) for row in session.execute(statement))


def active_pin_ids(session: Session, project_id: int) -> frozenset[str]:
    """The same predicate as the pin delete guard, evaluated by SQLite."""
    return frozenset(
        session.scalars(
            select(DesignQuickReview.target_id).where(
                DesignQuickReview.project_id == project_id,
                DesignQuickReview.consumed_at.is_(None),
                DesignQuickReview.expires_at > func.current_timestamp(),
            )
        )
    )


def _preview_origins(rows: tuple[RetentionRow, ...], age_enabled: bool) -> dict[str, Any]:
    return {
        origin: {
            "count": sum(row.origin == origin for row in rows),
            "stored_bytes": sum(row.stored_bytes for row in rows if row.origin == origin),
            "expanded_bytes": sum(row.expanded_bytes for row in rows if row.origin == origin),
            "past_age_count": sum(row.past_age for row in rows if row.origin == origin) if age_enabled else None,
        }
        for origin in _ORIGINS
    }


def _verify_retention_anchor(scope: access.AdminArchiveScope, latest: RetentionRow, required: bool) -> str:
    if not required:
        return "not_checked"
    # Payload loading stays outside the deterministic codec-failure boundary.
    row = ComposedHistoryReader(scope)._quick(latest.id)
    _payload = row.payload
    try:
        decode_stored_quick_design(row, scope.project_id)
    except SnapshotError:
        return "unusable"
    return "valid"


def _retention_projection(plan: RetentionPlan) -> dict[str, Any]:
    return {
        "exclusion_reason": plan.exclusion_reason,
        "projected_cleanup_status": plan.projected_cleanup_status,
        "projected_cleanup_reason": "latest_unusable" if plan.projected_cleanup_status == "cleanup_suspended" else None,
        "limits_unmet": {"age": plan.age_unmet, "size": plan.size_unmet},
        "scheduled_bytes_after_plan": plan.scheduled_bytes_after_plan,
        "scheduled_bytes_after_batch": plan.scheduled_bytes_after_batch,
        "full_plan": {"count": len(plan.full_plan), "stored_bytes": sum(row.stored_bytes for row in plan.full_plan)},
        "next_batch": {
            "count": len(plan.next_batch),
            "stored_bytes": sum(row.stored_bytes for row in plan.next_batch),
            "first_capture_seq": plan.next_batch[0].capture_seq if plan.next_batch else None,
            "last_capture_seq": plan.next_batch[-1].capture_seq if plan.next_batch else None,
            "partial": len(plan.next_batch) < len(plan.full_plan),
        },
    }


def _safety_pause(scope: access.AdminArchiveScope) -> str | None:
    """Unconfigured/broken accounting dominates exclusions; None means normal planning may continue."""
    state = read_safety_state(scope.session)
    if not state.valid:
        return UNAVAILABLE
    if not state.configured:
        return SAFETY_UNCONFIGURED
    return None


def _latest_projection(latest: RetentionRow | None, verification: str) -> dict[str, Any] | None:
    if latest is None:
        return None
    return {"id": latest.id, "capture_seq": latest.capture_seq, "verification": verification}


def _safety_paused_projection(rows: tuple[RetentionRow, ...], reason: str) -> dict[str, Any]:
    """Zero CURRENT permitted plans with fresh project metadata bytes; limits stay unevaluated."""
    scheduled_bytes = sum(row.stored_bytes for row in rows if row.origin == "scheduled")
    return {
        "exclusion_reason": reason,
        "projected_cleanup_status": "cleanup_suspended",
        "projected_cleanup_reason": reason,
        "limits_unmet": {"age": None, "size": None},
        "scheduled_bytes_after_plan": scheduled_bytes,
        "scheduled_bytes_after_batch": scheduled_bytes,
        "full_plan": {"count": 0, "stored_bytes": 0},
        "next_batch": {
            "count": 0,
            "stored_bytes": 0,
            "first_capture_seq": None,
            "last_capture_seq": None,
            "partial": False,
        },
    }


def cleanup_preview(scope: access.AdminArchiveScope, *, automatic: bool) -> dict[str, Any]:
    """Explain a hypothetical next batch; no plan or outcome is persisted/executed."""
    now = datetime.utcnow()
    policy = scope.config.design_history.quick
    project = scope.session.execute(project_lifecycle_query(scope.project_id)).one()
    lifecycle = project_lifecycle(project)
    rows = retention_rows(scope.session, scope.project_id, age_cutoff(policy, now))
    latest = next((row for row in reversed(rows) if row.origin == "scheduled"), None)
    pause = _safety_pause(scope)
    metadata = {
        "project_id": scope.project_id,
        "evaluated_at": _utc(now),
        "lifecycle": lifecycle,
        "policy": policy_view(scope),
        "automatic_cleanup_available": automatic,
        "origins": _preview_origins(rows, policy.age.enabled),
        "latest_scheduled": _latest_projection(latest, "not_checked" if pause is not None else ""),
    }
    if pause is not None:
        # No payload query, codec or DML runs for a paused preview.
        return {**metadata, **_safety_paused_projection(rows, pause)}
    required = lifecycle == "active" and (policy.age.enabled or policy.size.enabled)
    verification = _verify_retention_anchor(scope, latest, required) if latest else None
    pins = active_pin_ids(scope.session, scope.project_id)
    plan = plan_quick_retention(
        rows, policy, pinned_ids=pins, lifecycle=lifecycle, latest_valid=verification == "valid"
    )
    return {
        **metadata,
        "latest_scheduled": _latest_projection(latest, verification),
        **_retention_projection(plan),
    }
