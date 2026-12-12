"""Automatic quick cleanup keeps the verified anchor and deletes only bounded batches."""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta

import pytest

from src.config import QuickHistoryPolicy
from src.services import design_quick_storage_service as storage
from tests.quick_capture_helpers import (
    NOW,
    QuickDb,
    blob_encoded,
    current_encoded,
    insert_row,
    insert_rows,
    pin,
    quick_db,
    run_unit,
    seqs,
    status,
    wrap,
)

pytestmark = pytest.mark.integration
OLD = NOW - timedelta(days=30)
KIB = 1024


def _policy(*, age_days: int | None = 7, size_bytes: int | None = None) -> QuickHistoryPolicy:
    return QuickHistoryPolicy.model_validate(
        {
            "age": {"enabled": age_days is not None, "days": age_days or 7},
            "size": {"enabled": size_bytes is not None, "bytes": size_bytes},
        }
    )


def _old_rows(db: QuickDb, sizes: list[int]) -> list[str]:
    return insert_rows(db, [(blob_encoded(size), OLD) for size in sizes])


def _anchor(db: QuickDb, created_at: datetime = NOW - timedelta(days=10)) -> int:
    encoded = current_encoded(db)
    insert_row(db, encoded, created_at=created_at)
    return encoded.stored_bytes


def test_should_delete_only_unprotected_rows_past_the_age_cutoff(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, blob_encoded(11), created_at=OLD, origin="restore_protection")
    insert_row(quick_db, blob_encoded(12), created_at=NOW - timedelta(days=7))
    pin(quick_db, insert_row(quick_db, blob_encoded(13), created_at=NOW - timedelta(days=20)))
    insert_row(quick_db, blob_encoded(14), created_at=NOW + timedelta(days=1))
    _anchor(quick_db)

    result = run_unit(quick_db)

    assert (result.capture_status, result.deleted_rows, result.cleanup_status) == ("unchanged", 1, "limits_unmet")
    assert seqs(quick_db) == [2, 3, 4, 5, 6]
    assert status(quick_db)["cleanup_status"] == "limits_unmet"


def test_should_complete_age_cleanup_while_keeping_an_old_verified_anchor(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    _anchor(quick_db)

    result = run_unit(quick_db)

    assert (result.deleted_rows, result.deleted_bytes, result.cleanup_status) == (1, 10, "cleanup_complete")
    assert seqs(quick_db) == [2]
    assert (status(quick_db)["cleanup_status"], status(quick_db)["cleanup_reason"]) == ("cleanup_complete", None)


def test_should_delete_at_most_500_rows_per_unit_and_finish_in_the_next_unit(quick_db: QuickDb) -> None:
    _old_rows(quick_db, [1] * 501)
    _anchor(quick_db)

    first = run_unit(quick_db)
    second = run_unit(quick_db)

    assert (first.deleted_rows, first.cleanup_status) == (500, "cleanup_partial")
    assert (second.deleted_rows, second.cleanup_status) == (1, "cleanup_complete")
    assert seqs(quick_db) == [502]


@pytest.mark.parametrize(
    ("sizes", "deleted", "expected"),
    [([16 * KIB] * 4, 4, "cleanup_complete"), ([16 * KIB] * 3 + [16 * KIB + 1, 1], 3, "cleanup_partial")],
    ids=["exact-budget", "large-row-blocks-later-rows"],
)
def test_should_stop_a_batch_at_the_byte_budget_without_skipping_a_large_row(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, sizes: list[int], deleted: int, expected: str
) -> None:
    monkeypatch.setattr(storage, "MAX_DELETE_BYTES", 64 * KIB)
    _old_rows(quick_db, sizes)
    _anchor(quick_db)

    result = run_unit(quick_db)

    assert (result.deleted_rows, result.deleted_bytes, result.cleanup_status) == (deleted, deleted * 16 * KIB, expected)
    assert seqs(quick_db)[0] == deleted + 1


def test_should_count_the_anchor_toward_the_size_quota(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(100), created_at=NOW - timedelta(days=1))
    insert_row(quick_db, blob_encoded(50), created_at=NOW - timedelta(days=1))
    anchor_bytes = _anchor(quick_db)

    result = run_unit(quick_db, policy=_policy(age_days=None, size_bytes=anchor_bytes + 100))

    assert (result.deleted_rows, result.deleted_bytes, result.cleanup_status) == (1, 100, "cleanup_complete")
    assert seqs(quick_db) == [2, 3]


def test_should_report_limits_unmet_when_the_anchor_alone_exceeds_the_quota(quick_db: QuickDb) -> None:
    _anchor(quick_db)

    result = run_unit(quick_db, policy=_policy(age_days=None, size_bytes=1))

    assert (result.deleted_rows, result.cleanup_status) == (0, "limits_unmet")
    assert seqs(quick_db) == [1]


def test_should_count_pinned_rows_toward_the_size_quota(quick_db: QuickDb) -> None:
    pin(quick_db, insert_row(quick_db, blob_encoded(100), created_at=NOW - timedelta(days=1)))
    anchor_bytes = _anchor(quick_db)

    result = run_unit(quick_db, policy=_policy(age_days=None, size_bytes=anchor_bytes + 50))

    assert (result.deleted_rows, result.cleanup_status) == (0, "limits_unmet")
    assert seqs(quick_db) == [1, 2]


def test_should_not_evaluate_cleanup_when_both_rules_are_disabled(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    _anchor(quick_db)

    result = run_unit(quick_db, policy=_policy(age_days=None))

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == ("unchanged", None, None)
    assert seqs(quick_db) == [1, 2]
    assert (status(quick_db)["cleanup_status"], status(quick_db)["cleanup_reason"]) == (None, None)


def test_should_honor_a_pin_added_after_the_read_phase(quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> None:
    _old_rows(quick_db, [10])
    late_pin = _old_rows(quick_db, [11])[0]
    _anchor(quick_db)
    wrap(monkeypatch, "decode_stored_quick_design", lambda *_args: pin(quick_db, late_pin))

    result = run_unit(quick_db)

    assert (result.deleted_rows, result.cleanup_status) == (1, "limits_unmet")
    assert seqs(quick_db) == [2, 3]


def test_should_leave_history_when_the_deadline_passes_before_the_cleanup_writer(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    _anchor(quick_db)
    ticks = itertools.chain([0.0], itertools.repeat(31.0))

    result = run_unit(quick_db, clock=lambda: next(ticks))

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        "deadline_exceeded",
        None,
        "deadline_exceeded",
    )
    assert seqs(quick_db) == [1, 2]
    assert status(quick_db)["cleanup_reason"] == "deadline_exceeded"
