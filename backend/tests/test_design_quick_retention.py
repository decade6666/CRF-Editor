"""Pure retention planning never mutates history or its caller-owned inputs."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from src.config import QuickHistoryPolicy
from src.services.design_quick_retention import RetentionPlan, RetentionRow, plan_quick_retention

pytestmark = pytest.mark.unit
MIB = 1024 * 1024


def _row(seq: int, size: int = 10, *, old: bool = True, origin: str = "scheduled") -> RetentionRow:
    return RetentionRow(f"{seq:032x}", seq, origin, size, size * 2, old)


def _policy(*, age: bool = True, cap: int | None = None) -> QuickHistoryPolicy:
    return QuickHistoryPolicy.model_validate(
        {"age": {"enabled": age}, "size": {"enabled": cap is not None, "bytes": cap}}
    )


def _plan(
    rows: tuple[RetentionRow, ...],
    *,
    age: bool = True,
    cap: int | None = None,
    pins: frozenset[str] = frozenset(),
    lifecycle: str = "active",
    valid: bool = True,
) -> RetentionPlan:
    return plan_quick_retention(
        rows, _policy(age=age, cap=cap), pinned_ids=pins, lifecycle=lifecycle, latest_valid=valid
    )


def test_should_exempt_a_verified_old_anchor_from_age_unmet() -> None:
    result = _plan((_row(1),))
    assert result.full_plan == result.next_batch == ()
    assert result.age_unmet is False
    assert result.projected_cleanup_status == "cleanup_complete"


def test_should_charge_latest_and_pins_to_quota_without_selecting_them() -> None:
    rows = (_row(1), _row(2), _row(3))
    result = _plan(rows, age=False, cap=5, pins=frozenset({rows[1].id}))
    assert [row.id for row in result.full_plan] == [rows[0].id]
    assert result.size_unmet is True
    assert result.age_unmet is None
    assert result.scheduled_bytes_after_plan == 20
    assert result.projected_cleanup_status == "limits_unmet"


def test_should_union_age_then_quota_without_double_counting_or_changing_inputs() -> None:
    rows = (_row(3, old=False), _row(2), _row(1, old=False))
    result = _plan(rows, cap=10)
    assert [row.capture_seq for row in result.full_plan] == [1, 2]
    assert result.scheduled_bytes_after_plan == result.scheduled_bytes_after_batch == 10
    assert result.age_unmet is False and result.size_unmet is False
    assert [row.capture_seq for row in rows] == [3, 2, 1]
    with pytest.raises(FrozenInstanceError):
        rows[0].stored_bytes = 1


def test_should_leave_expired_pins_as_age_unmet_but_exempt_the_verified_anchor() -> None:
    rows = (_row(1), _row(2))
    result = _plan(rows, pins=frozenset({rows[0].id, rows[1].id}))
    assert result.full_plan == ()
    assert result.age_unmet is True
    assert result.projected_cleanup_status == "limits_unmet"


def test_should_use_sequence_not_metadata_order_or_age_for_the_latest_anchor() -> None:
    rows = (_row(9), _row(2, old=False), _row(4))
    result = _plan(rows)
    assert [row.capture_seq for row in result.full_plan] == [4]
    assert result.age_unmet is False


def test_should_never_charge_protection_rows_to_scheduled_quota_or_select_them() -> None:
    result = _plan((_row(1), _row(2, 1000, origin="restore_protection")), cap=10)
    assert result.full_plan == ()
    assert result.size_unmet is False and result.age_unmet is False
    assert result.scheduled_bytes_after_plan == 10


@pytest.mark.parametrize("rows", [(), (_row(1, origin="restore_protection"),)])
def test_should_complete_enabled_empty_scheduled_history(rows: tuple[RetentionRow, ...]) -> None:
    result = _plan(rows, valid=False)
    assert result.projected_cleanup_status == "cleanup_complete"
    assert result.full_plan == ()
    assert result.age_unmet is False


@pytest.mark.parametrize("lifecycle", ["active", "unowned"])
def test_should_prioritize_disabled_over_unowned_and_leave_outcomes_null(lifecycle: str) -> None:
    result = _plan((_row(1),), age=False, lifecycle=lifecycle, valid=False)
    assert result.exclusion_reason == "disabled"
    assert result.projected_cleanup_status is None
    assert result.age_unmet is None and result.size_unmet is None
    assert result.full_plan == ()


def test_should_retain_unowned_history_and_report_enabled_unmet_rules() -> None:
    result = _plan((_row(1),), cap=5, lifecycle="unowned", valid=False)
    assert result.exclusion_reason == "unowned"
    assert result.projected_cleanup_status is None
    assert result.full_plan == ()
    assert result.age_unmet is True and result.size_unmet is True


def test_should_suspend_corrupt_latest_even_when_no_rows_would_be_candidates() -> None:
    result = _plan((_row(1, old=False), _row(2, old=False)), valid=False)
    assert result.projected_cleanup_status == "cleanup_suspended"
    assert result.full_plan == result.next_batch == ()
    assert result.age_unmet is False


def test_should_not_fall_back_to_an_older_anchor_after_latest_verification_fails() -> None:
    result = _plan((_row(1), _row(2)), cap=1, valid=False)
    assert result.full_plan == ()
    assert result.projected_cleanup_status == "cleanup_suspended"
    assert result.age_unmet is True and result.size_unmet is True


def test_should_treat_exact_quota_equality_as_met() -> None:
    result = _plan((_row(1), _row(2)), age=False, cap=20)
    assert result.full_plan == ()
    assert result.size_unmet is False


def test_should_not_make_batch_truncation_a_full_plan_unmet_failure() -> None:
    result = _plan(tuple(_row(seq) for seq in range(1, 503)))
    assert len(result.full_plan) == 501 and len(result.next_batch) == 500
    assert result.age_unmet is False
    assert result.projected_cleanup_status == "cleanup_partial"
    assert result.scheduled_bytes_after_plan == 10
    assert result.scheduled_bytes_after_batch == 20


def test_should_prioritize_partial_before_full_plan_limits_unmet() -> None:
    rows = tuple(_row(seq) for seq in range(1, 504))
    result = _plan(rows, cap=1, pins=frozenset({rows[-2].id}))
    assert len(result.full_plan) == 501 and len(result.next_batch) == 500
    assert result.age_unmet is True and result.size_unmet is True
    assert result.projected_cleanup_status == "cleanup_partial"


def test_should_stop_at_the_first_over_budget_row_without_skipping_to_smaller_rows() -> None:
    rows = tuple(_row(seq, size * MIB) for seq, size in enumerate((31, 32, 2, 1, 1), 1))
    result = _plan(rows)
    assert [row.capture_seq for row in result.next_batch] == [1, 2]
    assert sum(row.stored_bytes for row in result.next_batch) == 63 * MIB
    assert result.projected_cleanup_status == "cleanup_partial"


def test_should_allow_exactly_64_mib_in_the_next_batch() -> None:
    result = _plan((_row(1, 32 * MIB), _row(2, 32 * MIB), _row(3)))
    assert len(result.next_batch) == 2
    assert result.projected_cleanup_status == "cleanup_complete"


def test_should_keep_enabled_underflow_age_met_when_sql_reports_no_expired_rows() -> None:
    result = _plan((_row(1, old=False), _row(2, old=False)))
    assert result.age_unmet is False
    assert result.full_plan == ()
