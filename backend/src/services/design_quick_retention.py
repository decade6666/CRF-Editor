"""Pure retention projection; no sessions, clocks, files or deletion execution."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.config import QuickHistoryPolicy
from src.services.design_quick_storage_service import QuickDeletionCandidate, take_deletion_batch


def age_cutoff(policy: QuickHistoryPolicy, now: datetime) -> datetime | None:
    """An unrepresentably old cutoff has no possible expired SQLite design row."""
    if not policy.age.enabled:
        return None
    try:
        return now - timedelta(days=policy.age.days)
    except OverflowError:
        return None


@dataclass(frozen=True)
class RetentionRow:
    id: str
    capture_seq: int
    origin: str
    stored_bytes: int
    expanded_bytes: int
    past_age: bool


@dataclass(frozen=True)
class RetentionPlan:
    full_plan: tuple[QuickDeletionCandidate, ...]
    next_batch: tuple[QuickDeletionCandidate, ...]
    exclusion_reason: str | None
    projected_cleanup_status: str | None
    age_unmet: bool | None
    size_unmet: bool | None
    scheduled_bytes_after_plan: int
    scheduled_bytes_after_batch: int


def _selection(
    scheduled: tuple[RetentionRow, ...], policy: QuickHistoryPolicy, pinned_ids: frozenset[str]
) -> tuple[QuickDeletionCandidate, ...]:
    anchor_id = scheduled[-1].id if scheduled else None
    eligible = tuple(row for row in scheduled if row.id != anchor_id and row.id not in pinned_ids)
    chosen = {row.id for row in eligible if policy.age.enabled and row.past_age}
    remaining = sum(row.stored_bytes for row in scheduled if row.id not in chosen)
    if policy.size.enabled:
        for row in eligible:
            if remaining <= policy.size.bytes:
                break
            if row.id not in chosen:
                chosen.add(row.id)
                remaining -= row.stored_bytes
    return tuple(
        QuickDeletionCandidate(row.id, row.capture_seq, row.stored_bytes) for row in eligible if row.id in chosen
    )


def _projected_status(exclusion: str | None, unusable: bool, partial: bool, unmet: bool) -> str | None:
    if exclusion is not None:
        return None
    if unusable:
        return "cleanup_suspended"
    if partial:
        return "cleanup_partial"
    return "limits_unmet" if unmet else "cleanup_complete"


def plan_quick_retention(
    rows: Sequence[RetentionRow],
    policy: QuickHistoryPolicy,
    *,
    pinned_ids: frozenset[str],
    lifecycle: str,
    latest_valid: bool,
) -> RetentionPlan:
    """Inputs are trusted metadata from one read snapshot; age truth comes from SQL."""
    scheduled = tuple(sorted((row for row in rows if row.origin == "scheduled"), key=lambda row: row.capture_seq))
    enabled = policy.age.enabled or policy.size.enabled
    exclusion = "disabled" if not enabled else ("unowned" if lifecycle == "unowned" else None)
    unusable = bool(scheduled) and not latest_valid
    chosen = _selection(scheduled, policy, pinned_ids) if exclusion is None and not unusable else ()
    batch = take_deletion_batch(chosen)
    chosen_ids = frozenset(row.id for row in chosen)
    anchor = scheduled[-1].id if scheduled and latest_valid and exclusion is None else None
    age_unmet = (
        any(row.past_age and row.id not in chosen_ids and row.id != anchor for row in scheduled)
        if policy.age.enabled
        else None
    )
    current_bytes = sum(row.stored_bytes for row in scheduled)
    after_plan = current_bytes - sum(row.stored_bytes for row in chosen)
    after_batch = current_bytes - sum(row.stored_bytes for row in batch)
    size_unmet = after_plan > policy.size.bytes if policy.size.enabled else None
    return RetentionPlan(
        chosen,
        batch,
        exclusion,
        _projected_status(exclusion, unusable, len(batch) < len(chosen), bool(age_unmet or size_unmet)),
        age_unmet,
        size_unmet,
        after_plan,
        after_batch,
    )
