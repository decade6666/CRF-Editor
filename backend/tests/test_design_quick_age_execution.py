"""Real age-based quick-history deletion through run_quick_round (C6 B11)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.config import QuickHistoryPolicy
from src.models.design_quick import DesignQuickStatus
from src.services import design_quick_round_service as rounds
from tests.quick_capture_helpers import (
    BARE,
    NOW,
    PLENTY,
    PROJECT,
    RECYCLED,
    UNOWNED,
    QuickDb,
    blob_encoded,
    clear_budgets,
    current_encoded,
    insert_row,
    insert_rows,
    pin,
    quick_db,  # noqa: F401
    seqs,
    status,
)

pytestmark = pytest.mark.integration
OLD = NOW - timedelta(days=30)


def _age_policy(days: int = 7) -> QuickHistoryPolicy:
    return QuickHistoryPolicy.model_validate({"age": {"enabled": True, "days": days}, "size": {"enabled": False}})


def _round(db: QuickDb, *, policy: QuickHistoryPolicy | None = None) -> rounds.QuickRoundResult:
    return rounds.run_quick_round(
        policy_loader=lambda: policy if policy is not None else _age_policy(),
        session_factory=lambda: Session(db.engine),
        now=lambda: NOW,
        free_bytes=lambda _session: PLENTY,
    )


def _round_row(db: QuickDb) -> dict[str, Any]:
    table = DesignQuickStatus.__table__
    with db.engine.connect() as connection:
        row = connection.execute(select(table).where(table.c.key == "round")).mappings().one()
    return dict(row)


def test_should_delete_only_old_unpinned_snapshots_through_a_round_and_record_matching_counters(
    quick_db: QuickDb,  # noqa: F811
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    pin(quick_db, insert_row(quick_db, blob_encoded(30), created_at=OLD))
    insert_row(quick_db, blob_encoded(40), created_at=OLD, origin="restore_protection")
    insert_row(quick_db, blob_encoded(20), created_at=OLD)
    insert_row(quick_db, blob_encoded(50), created_at=NOW - timedelta(days=1))
    insert_row(quick_db, current_encoded(quick_db), created_at=OLD)
    insert_row(quick_db, blob_encoded(60), created_at=OLD, project_id=RECYCLED)
    insert_row(quick_db, blob_encoded(70), created_at=OLD, project_id=UNOWNED)
    insert_row(quick_db, current_encoded(quick_db, BARE), created_at=NOW - timedelta(days=1), project_id=BARE)

    result = _round(quick_db)

    assert (result.status, result.units, result.captured, result.busy, result.failed) == (
        "completed",
        4,
        0,
        0,
        0,
    )
    assert (result.deleted_rows, result.deleted_bytes, result.persisted) == (2, 30, True)
    assert seqs(quick_db, PROJECT) == [2, 3, 5, 6]
    assert seqs(quick_db, RECYCLED) == [1]
    assert seqs(quick_db, UNOWNED) == [1]
    assert seqs(quick_db, BARE) == [1]
    state = status(quick_db, PROJECT)
    assert (state["capture_status"], state["cleanup_status"], state["cleanup_reason"]) == (
        "unchanged",
        "limits_unmet",
        None,
    )
    assert status(quick_db, RECYCLED)["capture_status"] == "skipped_recycled"
    assert status(quick_db, UNOWNED)["capture_status"] == "skipped_unowned"
    assert status(quick_db, BARE)["cleanup_status"] == "cleanup_complete"
    assert (_round_row(quick_db)["round_status"], _round_row(quick_db)["checked_at"]) == ("completed", NOW)


def test_should_need_more_than_one_round_for_more_than_one_deletion_batch(quick_db: QuickDb) -> None:  # noqa: F811
    insert_rows(quick_db, [(blob_encoded(1), OLD) for _ in range(501)])
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=10))

    first = _round(quick_db)

    assert (first.status, first.deleted_rows, first.deleted_bytes) == ("completed", 500, 500)
    assert seqs(quick_db, PROJECT) == [501, 502]
    assert status(quick_db, PROJECT)["cleanup_status"] == "cleanup_partial"

    second = _round(quick_db)

    assert (second.status, second.deleted_rows, second.deleted_bytes) == ("completed", 1, 1)
    assert seqs(quick_db, PROJECT) == [502]
    assert status(quick_db, PROJECT)["cleanup_status"] == "cleanup_complete"
    assert _round_row(quick_db)["round_status"] == "completed"


def test_should_delete_nothing_through_a_round_while_the_safety_budget_is_unconfigured(quick_db: QuickDb) -> None:  # noqa: F811
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=10))
    before = seqs(quick_db, PROJECT)
    clear_budgets(quick_db)

    result = _round(quick_db)

    assert (result.status, result.deleted_rows, result.deleted_bytes, result.failed) == (
        "completed",
        0,
        0,
        0,
    )
    assert seqs(quick_db, PROJECT) == before == [1, 2]
    state = status(quick_db, PROJECT)
    assert (state["capture_status"], state["cleanup_status"], state["cleanup_reason"]) == (
        None,
        "cleanup_suspended",
        "safety_unconfigured",
    )
    assert _round_row(quick_db)["round_status"] == "completed"
