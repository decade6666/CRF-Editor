"""H2 pure admission arithmetic and default-pause behavior for the automatic quick unit."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest

from src.services import design_quick_safety_service as safety
from src.services.design_quick_safety_service import SafetyState
from tests.quick_capture_helpers import (
    NOW,
    PROJECT,
    SAFETY,
    QuickDb,
    blob_encoded,
    clear_budgets,
    configure_budgets,
    current_encoded,
    insert_row,
    open_quick_engine,
    quick_db as quick_db,
    rename_form,
    revision,
    run_unit,
    seqs,
    status,
)

pytestmark = pytest.mark.integration
MIB = 1024 * 1024

OLD = NOW - timedelta(days=30)


def state(
    scheduled_limit: int | None,
    protection_limit: int | None = None,
    *,
    scheduled: int = 0,
    protection: int = 0,
    valid: bool = True,
) -> SafetyState:
    return SafetyState(valid, scheduled_limit, protection_limit, scheduled, protection, 1 if scheduled else 0, 0)


def _floor(limit: int, payload: int) -> int:
    """Required free bytes for an empty protection budget: floor + 2p + 2*reserve."""
    return safety.MIN_FREE_BYTES + 2 * payload + 2 * limit


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (1, None),
        (0, None),
        (-1, "protection_reserve"),
        (-(1 << 20), "protection_reserve"),
    ],
    ids=["roomy", "reserve-exact", "reserve-one-short", "reserve-much-short"],
)
def test_should_enforce_exact_scheduled_reserve_arithmetic(delta: int, expected: str | None) -> None:
    limit, payload = 10 * MIB, MIB
    current = state(limit, limit)
    assert safety.scheduled_refusal(current, payload, _floor(limit, payload) + delta) == expected


@pytest.mark.parametrize(
    ("delta", "expected"),
    [(1, None), (0, None), (-1, "storage_floor")],
    ids=["floor-roomy", "floor-exact", "floor-one-short"],
)
def test_should_enforce_the_ordinary_physical_floor_before_the_quota(delta: int, expected: str | None) -> None:
    limit, payload = 10 * MIB, MIB
    # A fully used protection budget removes the reserve term, isolating the floor + 2p check.
    current = state(limit, 1, scheduled=0, protection=1)
    assert safety.scheduled_refusal(current, payload, safety.MIN_FREE_BYTES + 2 * payload + delta) == expected


def test_should_pass_a_configured_scheduled_insertion_at_exact_limit_equality() -> None:
    limit = 10 * MIB
    free = safety.MIN_FREE_BYTES + 2 * limit + 2 * limit
    at_limit = state(limit, limit, scheduled=limit)
    assert safety.scheduled_refusal(at_limit, 0, free) is None
    assert safety.scheduled_refusal(at_limit, 1, free) == "scheduled_limit"


def test_should_refuse_protection_insertion_one_byte_over_and_admit_equality() -> None:
    limit = 10 * MIB
    free = safety.MIN_FREE_BYTES + 2 * limit
    equal = state(limit, limit, protection=limit - 1)
    assert safety.protection_refusal(equal, 1, free) is None
    over = state(limit, limit, protection=limit)
    assert safety.protection_refusal(over, 1, free) == "protection_limit"


def test_should_refuse_protection_below_the_physical_floor_before_the_quota() -> None:
    limit = 10 * MIB
    assert safety.protection_refusal(state(limit, limit), 1, safety.MIN_FREE_BYTES) == "storage_floor"


@pytest.mark.parametrize(
    ("limits", "expected"),
    [((None, None), "unconfigured"), ((1, None), "accounting_unavailable"), ((0, 1), "accounting_unavailable")],
)
def test_should_treat_null_budgets_as_unconfigured_and_damaged_pairs_as_unavailable(
    limits: tuple[object, object], expected: str
) -> None:
    valid = limits == (None, None)
    current = SafetyState(valid, *limits)
    assert safety.scheduled_refusal(current, 1, 1 << 40) == expected
    assert safety.protection_refusal(current, 1, 1 << 40) == expected


def test_should_pause_capture_and_retention_when_budgets_are_null(quick_db: QuickDb) -> None:
    clear_budgets(quick_db)
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "未配置预算")

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        None,
        "cleanup_suspended",
        "safety_unconfigured",
    )
    assert (result.persisted, seqs(quick_db)) == (True, [1, 2])
    state_row = status(quick_db)
    assert (state_row["capture_status"], state_row["cleanup_status"], state_row["cleanup_reason"]) == (
        None,
        "cleanup_suspended",
        "safety_unconfigured",
    )
    assert state_row["last_checked_revision"] is None


def test_should_pause_unchanged_units_instead_of_cleaning_when_budgets_are_null(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    clear_budgets(quick_db)
    tag = revision(quick_db)

    unchanged = run_unit(quick_db)

    assert (unchanged.capture_status, unchanged.cleanup_status, unchanged.cleanup_reason) == (
        None,
        "cleanup_suspended",
        "safety_unconfigured",
    )
    assert unchanged.deleted_rows == 0
    assert status(quick_db)["last_checked_revision"] is None
    assert seqs(quick_db) == [1, 2]
    assert revision(quick_db) == tag


def test_should_not_decode_latest_or_advance_checked_revision_when_unconfigured(quick_db: QuickDb) -> None:
    rename_form(quick_db, "未配置不落盘")
    clear_budgets(quick_db)

    result = run_unit(quick_db)

    assert result.capture_status is None
    assert seqs(quick_db) == []
    assert status(quick_db)["last_checked_revision"] is None


def test_should_count_broken_accounting_as_a_real_failure(quick_db: QuickDb, caplog: pytest.LogCaptureFixture) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    with quick_db.engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        connection.exec_driver_sql(
            "UPDATE design_quick_safety_state SET scheduled_limit_bytes=0,protection_limit_bytes=1"
        )
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
    caplog.set_level(logging.WARNING, logger="src.services.design_quick_capture_service")

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        "failed_internal",
        "cleanup_suspended",
        "accounting_unavailable",
    )
    assert seqs(quick_db) == [1]
    state_row = status(quick_db)
    assert (state_row["capture_status"], state_row["cleanup_status"], state_row["cleanup_reason"]) == (
        "failed_internal",
        "cleanup_suspended",
        "accounting_unavailable",
    )
    assert any("accounting unavailable" in record.getMessage() for record in caplog.records)


def test_should_pause_capture_but_run_old_policy_retention_on_quota_pause(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=OLD)
    # Two scheduled rows; a dirty design forces a capture decision, and the scheduled limit is
    # just above current usage so any positive payload refuses.
    with quick_db.engine.connect() as connection:
        usage = connection.exec_driver_sql(
            "SELECT scheduled_stored_bytes FROM design_quick_safety_state WHERE id=1"
        ).scalar_one()
    configure_budgets(quick_db, scheduled=usage, protection=SAFETY)
    rename_form(quick_db, "配额暂停")
    tag = revision(quick_db)
    caplog.set_level(logging.DEBUG, logger="src.services.design_quick_capture_service")
    before = revision(quick_db)

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status) == (None, "cleanup_complete")
    assert result.cleanup_reason.startswith("safety_scheduled_limit")
    assert result.deleted_rows == 1
    state_row = status(quick_db)
    assert state_row["capture_status"] is None
    assert state_row["last_checked_revision"] is None
    assert state_row["failed_revision"] is None
    assert state_row["cleanup_reason"].startswith("safety_scheduled_limit")
    assert revision(quick_db) == before == tag
    levels = {record.levelno for record in caplog.records if record.name.endswith("capture_service")}
    assert levels == {logging.DEBUG, logging.INFO} or levels == {logging.INFO}


def test_should_keep_the_pin_and_latest_anchor_during_quota_pause_retention(quick_db: QuickDb) -> None:
    from tests.quick_capture_helpers import pin, row_id

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    pinned = insert_row(quick_db, blob_encoded(10), created_at=OLD + timedelta(hours=1))
    anchor = insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    pin(quick_db, pinned)
    with quick_db.engine.connect() as connection:
        usage = connection.exec_driver_sql(
            "SELECT scheduled_stored_bytes FROM design_quick_safety_state WHERE id=1"
        ).scalar_one()
    configure_budgets(quick_db, scheduled=usage, protection=SAFETY)
    rename_form(quick_db, "配额暂停保留")

    result = run_unit(quick_db)

    assert (result.deleted_rows, result.cleanup_status) == (1, "limits_unmet")
    assert set(seqs(quick_db)) == {2, 3}
    assert row_id(quick_db, 2) == pinned and row_id(quick_db, 3) == anchor


def test_should_record_cleanup_fault_as_a_round_failure_during_quota_pause(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.quick_capture_helpers import fail

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    rename_form(quick_db, "配额清理失败")
    fail(monkeypatch, "delete_quick_snapshots", RuntimeError("synthetic"))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_reason) == (
        "failed_internal",
        "safety_scheduled_limit_cleanup_failed",
    )
    assert result.deleted_rows == 0


def test_should_not_advance_checked_revision_after_a_quota_pause(quick_db: QuickDb) -> None:
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    rename_form(quick_db, "零配额")

    result = run_unit(quick_db)

    assert result.capture_status is None
    assert seqs(quick_db) == []
    assert status(quick_db)["last_checked_revision"] is None


def test_should_pause_on_a_protection_reserve_shortage_distinct_from_scheduled(
    quick_db: QuickDb,
) -> None:
    payload = current_encoded(quick_db).stored_bytes
    reserve = 8 * MIB
    configure_budgets(quick_db, scheduled=SAFETY, protection=reserve)
    rename_form(quick_db, "保护预留")
    free = safety.MIN_FREE_BYTES + 2 * payload + 2 * reserve - 1

    result = run_unit(quick_db, free_bytes=lambda _session: free)

    assert result.capture_status is None
    assert result.cleanup_reason.startswith("safety_protection_reserve")
    assert seqs(quick_db) == []


def test_should_recover_a_quota_paused_dirty_project_in_a_later_unit(quick_db: QuickDb) -> None:
    with quick_db.engine.connect() as connection:
        usage = connection.exec_driver_sql(
            "SELECT scheduled_stored_bytes FROM design_quick_safety_state WHERE id=1"
        ).scalar_one()
    configure_budgets(quick_db, scheduled=max(usage, 1), protection=SAFETY)
    rename_form(quick_db, "先暂停")
    paused = run_unit(quick_db)

    configure_budgets(quick_db, scheduled=SAFETY, protection=SAFETY)
    recovered = run_unit(quick_db)

    assert paused.capture_status is None
    assert (recovered.capture_status, recovered.captured_seq) == ("captured", 1)


def test_should_keep_nulls_and_failure_counts_routine_pauses_at_debug(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    clear_budgets(quick_db)
    caplog.set_level(logging.DEBUG, logger="src.services.design_quick_capture_service")

    run_unit(quick_db)

    levels = [record.levelno for record in caplog.records if record.name.endswith("capture_service")]
    # F2: a routine recorded NULL-budget pause is DEBUG end-to-end, never one INFO per project.
    assert levels == [logging.DEBUG, logging.DEBUG]
    assert PROJECT


def _damage_budgets(db: QuickDb) -> None:
    """Make the singleton invalid without dropping it, so a later read still finds a row."""
    with db.engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        connection.exec_driver_sql(
            "UPDATE design_quick_safety_state SET scheduled_limit_bytes=0,protection_limit_bytes=1"
        )
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")


@contextmanager
def _write_lock(path) -> Iterator[None]:
    """Another process's writer holds BEGIN IMMEDIATE until the block exits."""
    holder = sqlite3.connect(path, isolation_level=None, timeout=0.1)
    holder.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        holder.execute("ROLLBACK")
        holder.close()


def test_should_count_a_ledger_broken_before_the_publish_writer_as_a_real_failure(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The read phase passes; damage committed before the writer makes admission fail once."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "写入期损坏")
    before_writer(monkeypatch, 1, lambda: _damage_budgets(quick_db))
    caplog.set_level(logging.WARNING, logger="src.services.design_quick_capture_service")

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_reason) == ("failed_internal", "accounting_unavailable")
    assert seqs(quick_db) == [1]
    assert status(quick_db)["cleanup_status"] == "cleanup_suspended"
    assert any("accounting unavailable" in record.getMessage() for record in caplog.records)


def test_should_pause_when_a_configured_pair_is_removed_before_the_publish_writer(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pair removed between the read phase and the writer becomes a recorded NULL pause."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "写入期移除")
    before_writer(monkeypatch, 1, lambda: clear_budgets(quick_db))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        None,
        "cleanup_suspended",
        "safety_unconfigured",
    )
    assert result.persisted is True
    assert status(quick_db)["cleanup_reason"] == "safety_unconfigured"
    assert seqs(quick_db) == [1]


def test_should_keep_old_history_when_the_writer_physical_floor_cannot_be_measured(
    quick_db: QuickDb,
) -> None:
    """Read-phase free space is roomy; the writer's own fresh probe reports a floor shortage."""
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "写入期磁盘")
    probes: list[int] = []

    def sampled(_session) -> int:
        probes.append(1)
        # First probe is the read phase; the writer's second probe claims an exhausted volume.
        return 1 << 40 if len(probes) == 1 else 1

    result = run_unit(quick_db, free_bytes=sampled)

    assert (result.capture_status, result.persisted) == ("failed_storage", False)
    assert len(probes) >= 2
    assert seqs(quick_db) == [1]


def test_should_skip_a_busy_quota_pause_writer_without_persisting(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read-phase quota decision opens its own writer; a held writer stays unrecorded."""
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    rename_form(quick_db, "配额忙")
    before = status(quick_db)
    with _write_lock(quick_db.path):
        short = open_quick_engine(quick_db.path, busy_ms=50)
        try:
            result = run_unit(quick_db, engine=short)
        finally:
            short.dispose()

    assert (result.capture_status, result.persisted) == ("skipped_busy", False)
    assert status(quick_db) == before
    assert seqs(quick_db) == [1, 2]


def test_should_skip_a_busy_standalone_safety_recheck_without_persisting(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unchanged unit still rechecks the ledger; a held writer is busy, never a pause record."""
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    before = status(quick_db)
    with _write_lock(quick_db.path):
        short = open_quick_engine(quick_db.path, busy_ms=50)
        try:
            result = run_unit(quick_db, engine=short)
        finally:
            short.dispose()

    assert (result.capture_status, result.persisted) == ("skipped_busy", False)
    assert status(quick_db) == before
    assert seqs(quick_db) == [1, 2]


def test_should_pause_the_standalone_writer_when_the_pair_is_removed_before_it(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unchanged unit's own writer rechecks safety first; a removed pair pauses, never cleans."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    before_writer(monkeypatch, 1, lambda: clear_budgets(quick_db))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        None,
        "cleanup_suspended",
        "safety_unconfigured",
    )
    assert result.deleted_rows == 0
    assert status(quick_db)["cleanup_reason"] == "safety_unconfigured"
    assert seqs(quick_db) == [1, 2]


def test_should_count_a_standalone_ledger_broken_before_its_writer_as_a_real_failure(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Damage committed before the unchanged unit's writer is a real failure, not a pause."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    before_writer(monkeypatch, 1, lambda: _damage_budgets(quick_db))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_reason) == ("failed_internal", "accounting_unavailable")
    assert status(quick_db)["cleanup_reason"] == "accounting_unavailable"


def test_should_skip_the_quota_pause_retention_when_the_design_changed_before_its_writer(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pause writer rechecks the observed revision; a redesign before it deletes nothing."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    rename_form(quick_db, "配额漂移")
    before_writer(monkeypatch, 1, lambda: rename_form(quick_db, "配额漂移后改"))

    result = run_unit(quick_db)

    assert result.capture_status == "skipped_changed"
    assert result.deleted_rows == 0
    assert seqs(quick_db) == [1, 2]


def test_should_keep_old_history_when_the_writer_probe_raises(
    quick_db: QuickDb,
) -> None:
    """Read-phase probe succeeds; the writer's own probe raising OSError is a storage failure."""
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "写入探测失败")
    calls = 0

    def sampled(_session) -> int:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("synthetic writer probe failure")
        return 1 << 40

    result = run_unit(quick_db, free_bytes=sampled)

    assert (result.capture_status, result.persisted) == ("failed_storage", False)
    assert calls >= 2
    assert seqs(quick_db) == [1]


def test_should_record_a_quota_pause_discovered_only_under_the_publish_writer(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read phase admits; a budget lowered before the writer pauses inside ``_publish_in``."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "写入期配额")
    before_writer(monkeypatch, 1, lambda: configure_budgets(quick_db, scheduled=1, protection=SAFETY))

    result = run_unit(quick_db)

    assert (result.capture_status, result.persisted) == (None, True)
    assert result.cleanup_reason.startswith("safety_scheduled_limit")
    assert status(quick_db)["capture_status"] is None
    assert seqs(quick_db) == [1]


def test_should_report_a_quota_pause_writer_failure_without_advancing_the_checked_revision(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A quota decision reached under the writer, then faulted, records one failed round."""
    from tests.quick_capture_helpers import before_writer, fail

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "写入期配额失败")
    before_writer(monkeypatch, 1, lambda: configure_budgets(quick_db, scheduled=1, protection=SAFETY))
    fail(monkeypatch, "_write_status", RuntimeError("synthetic"))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_reason) == (
        "failed_internal",
        "safety_scheduled_limit_cleanup_failed",
    )
    assert result.persisted is False
    assert seqs(quick_db) == [1]


def test_should_pause_the_quota_pause_writer_when_the_pair_was_removed_before_it(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read phase returns a quota refusal; its writer recheck sees the configured pair removed."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "配额写入前移除")
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    before_writer(monkeypatch, 1, lambda: clear_budgets(quick_db))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        None,
        "cleanup_suspended",
        "safety_unconfigured",
    )
    assert result.persisted is True
    assert status(quick_db)["cleanup_reason"] == "safety_unconfigured"


def test_should_fail_the_quota_pause_writer_when_the_ledger_broke_before_it(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The quota-pause writer recheck finds damaged accounting; it records a real failure."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "配额写入前损坏")
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    before_writer(monkeypatch, 1, lambda: _damage_budgets(quick_db))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_reason) == ("failed_internal", "accounting_unavailable")
    assert status(quick_db)["cleanup_reason"] == "accounting_unavailable"


def test_should_stop_an_unconfigured_pause_when_the_stop_event_is_set_during_the_read(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop requested while the safety read pauses the unit returns stopped, never a pause write."""
    import threading

    from tests.quick_capture_helpers import spy

    clear_budgets(quick_db)
    stop = threading.Event()
    real = safety.read_safety_state

    def stopping(session):
        state = real(session)
        stop.set()
        return state

    monkeypatch.setattr("src.services.design_quick_capture_service.read_safety_state", stopping)
    calls = spy(monkeypatch, "_write_status")

    result = run_unit(quick_db, stop=stop)

    assert (result.stopped, result.persisted) == (True, False)
    assert calls == []


def _observed(scheduled_hits: int = 0, protection_hits: int = 0) -> dict[str, object]:
    return {
        "scheduled_limit_count": scheduled_hits,
        "protection_reserve_count": protection_hits,
        "latest_checked_at": None,
    }


def _advisory(
    limit: int,
    *,
    scheduled: int = 0,
    protection: int = 0,
    floor: int,
) -> tuple[str, str]:
    current = SafetyState(True, limit, limit, scheduled, protection, 0, 0)
    return safety._admissions(current, floor, _observed())


def test_should_label_an_exhausted_protection_budget_as_a_restore_limit() -> None:
    limit = 10 * MIB
    # F3: exhausted protection keeps restore blocked but leaves the unused reserve at 0.
    assert _advisory(limit, protection=limit, floor=1 << 40) == ("advisory_ready", "protection_limit")


def test_should_label_an_exhausted_scheduled_budget() -> None:
    limit = 10 * MIB
    assert _advisory(limit, scheduled=limit, floor=1 << 40) == ("scheduled_limit", "advisory_ready")


def test_should_label_a_physical_floor_shortage_when_nothing_else_blocks() -> None:
    # Full protection budget makes the reserve term zero; only the ordinary floor applies.
    assert _advisory(10 * MIB, protection=10 * MIB, floor=safety.MIN_FREE_BYTES - 1) == (
        "storage_floor",
        "protection_limit",
    )


def test_should_keep_usage_labels_ahead_of_a_missing_floor_sample() -> None:
    limit = 10 * MIB
    # An exhausted quota already answers; an unknown floor only rewrites a free label.
    assert _advisory(limit, scheduled=limit, floor=None) == ("scheduled_limit", "storage_unavailable")


def _enabled_policy():
    from src.config import QuickHistoryPolicy

    return QuickHistoryPolicy()


@contextmanager
def _sql_trace(db: QuickDb) -> Iterator[list[str]]:
    """Record the real driver SQL so a ROLLBACK can be proven to precede any DELETE."""
    from sqlalchemy import event

    statements: list[str] = []

    def observe(_conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        statements.append(sql.strip().lower())

    event.listen(db.engine, "before_cursor_execute", observe)
    try:
        yield statements
    finally:
        event.remove(db.engine, "before_cursor_execute", observe)


def test_should_roll_back_the_refused_writer_before_a_separate_retention_transaction(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refused admission writer ends with ROLLBACK before a fresh writer's BEGIN/DELETE."""
    from tests.quick_capture_helpers import before_writer

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    rename_form(quick_db, "写入期配额回滚")
    # The read phase uses a roomy budget; a separate writer shrinks it before final admission.
    before_writer(monkeypatch, 1, lambda: configure_budgets(quick_db, scheduled=1, protection=SAFETY))

    with _sql_trace(quick_db) as statements:
        result = run_unit(quick_db)

    assert (result.capture_status, result.persisted) == (None, True)
    assert result.cleanup_reason.startswith("safety_scheduled_limit")
    assert result.deleted_rows == 1
    begins = [index for index, sql in enumerate(statements) if sql.startswith("begin immediate")]
    deletion = next(
        index for index, sql in enumerate(statements) if sql.startswith("delete from design_quick_snapshot")
    )
    writer_begins = [index for index in begins if index < deletion]
    # Two writers opened before the DELETE; the second BEGIN IMMEDIATE can only succeed in WAL
    # after the first writer ended, so the refused admission transaction closed before retention.
    assert len(writer_begins) >= 2
    admission_end, retention_begin = writer_begins[0], writer_begins[1]
    between = statements[admission_end + 1 : retention_begin]
    # The refused admission transaction performed no history DML at all.
    assert not any(
        sql.startswith(
            (
                "insert into design_quick_snapshot",
                "delete from design_quick_snapshot",
                "update design_quick_status",
                "insert into design_quick_status",
            )
        )
        for sql in between
    )
    # The single DELETE happens under the separate retention writer, before its status write.
    assert retention_begin < deletion
    assert seqs(quick_db) == [2]


def test_should_separately_retain_old_history_after_a_writer_time_quota_refusal(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the refused admission transaction ends, one ordinary retention writer deletes eligible rows."""
    from tests.quick_capture_helpers import before_writer, row_id

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=OLD)
    rename_form(quick_db, "写入期配额保留")
    before_writer(monkeypatch, 1, lambda: configure_budgets(quick_db, scheduled=1, protection=SAFETY))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status) == (None, "cleanup_complete")
    assert result.cleanup_reason.startswith("safety_scheduled_limit")
    assert result.deleted_rows == 1
    assert seqs(quick_db) == [2]
    row_id(quick_db, 2)
    assert status(quick_db)["last_checked_revision"] is None


def test_should_not_start_retention_when_the_unit_is_stopped_after_the_quota_read(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop requested during the read-phase quota decision must not open a pause writer."""
    from tests.quick_capture_helpers import spy
    import threading

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    rename_form(quick_db, "配额停止")
    stop = threading.Event()

    def free_bytes(_session: Any) -> int:
        stop.set()
        return 1 << 40

    deletes = spy(monkeypatch, "delete_quick_snapshots")

    result = run_unit(quick_db, stop=stop, free_bytes=free_bytes)

    assert (result.stopped, result.persisted) == (True, False)
    assert deletes == []
    assert seqs(quick_db) == [1, 2]


def test_should_not_start_retention_when_the_deadline_expires_after_the_quota_read(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read-phase quota starts a pause writer; an expired deadline before it must not run retention."""
    from tests.quick_capture_helpers import spy

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    rename_form(quick_db, "配额超时")
    # The read-phase gate still passes at 0; only the pause writer observes the expired deadline.
    ticks = iter([0.0, 0.0, 100.0])
    deletes = spy(monkeypatch, "delete_quick_snapshots")

    result = run_unit(quick_db, clock=lambda: next(ticks, 100.0), deadline_seconds=30.0)

    assert result.capture_status == "deadline_exceeded"
    assert deletes == []
    assert seqs(quick_db) == [1, 2]


def test_should_log_routine_recorded_pauses_at_debug_end_to_end(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    clear_budgets(quick_db)
    caplog.set_level(logging.DEBUG, logger="src.services.design_quick_capture_service")

    result = run_unit(quick_db)

    assert (result.capture_status, result.persisted, result.deleted_rows) == (None, True, 0)
    levels = [record.levelno for record in caplog.records if record.name.endswith("capture_service")]
    assert logging.INFO not in levels
    assert logging.DEBUG in levels


def test_should_log_a_recorded_quota_pause_with_cleanup_at_debug_end_to_end(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    """A fault-free recorded quota pause with retention disabled and no deletion is DEBUG end-to-end."""
    from src.config import QuickHistoryPolicy

    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    with quick_db.engine.connect() as connection:
        usage = connection.exec_driver_sql(
            "SELECT scheduled_stored_bytes FROM design_quick_safety_state WHERE id=1"
        ).scalar_one()
    configure_budgets(quick_db, scheduled=usage, protection=SAFETY)
    rename_form(quick_db, "配额日志")
    off = QuickHistoryPolicy.model_validate({"age": {"enabled": False}})
    caplog.set_level(logging.DEBUG, logger="src.services.design_quick_capture_service")

    result = run_unit(quick_db, policy=off)

    assert result.capture_status is None
    assert result.cleanup_reason == "safety_scheduled_limit"
    assert result.deleted_rows == 0
    levels = [record.levelno for record in caplog.records if record.name.endswith("capture_service")]
    assert logging.INFO not in levels
    assert logging.DEBUG in levels


def test_should_keep_a_latest_unusable_quota_pause_visible(quick_db: QuickDb, caplog: pytest.LogCaptureFixture) -> None:
    """An unusable anchor suffix is a real warning even though the base pause reason is routine."""
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "配额锚点不可用")
    configure_budgets(quick_db, scheduled=1, protection=SAFETY)
    caplog.set_level(logging.DEBUG, logger="src.services.design_quick_capture_service")

    result = run_unit(quick_db)

    assert result.cleanup_reason == "safety_scheduled_limit_latest_unusable"
    levels = [record.levelno for record in caplog.records if record.name.endswith("capture_service")]
    assert logging.INFO in levels


def test_should_keep_info_for_an_actual_deletion_pause(quick_db: QuickDb, caplog: pytest.LogCaptureFixture) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    with quick_db.engine.connect() as connection:
        usage = connection.exec_driver_sql(
            "SELECT scheduled_stored_bytes FROM design_quick_safety_state WHERE id=1"
        ).scalar_one()
    configure_budgets(quick_db, scheduled=usage, protection=SAFETY)
    rename_form(quick_db, "配额删除日志")
    caplog.set_level(logging.DEBUG, logger="src.services.design_quick_capture_service")

    result = run_unit(quick_db)

    assert result.deleted_rows == 1
    assert any(record.levelno == logging.INFO for record in caplog.records if record.name.endswith("capture_service"))


def test_should_align_advisory_capture_with_exhausted_protection_reserve() -> None:
    """Exhausted protection leaves reserve 0; capture is blocked only by scheduled/floor terms."""
    limit = 10 * MIB
    current = SafetyState(True, limit, limit, 0, limit, 0, 0)
    capture_admission, restore_admission = safety._admissions(current, 1 << 40, _observed())
    assert (capture_admission, restore_admission) == ("advisory_ready", "protection_limit")
    # And the exact scheduler agrees: a positive payload still fits a roomy scheduled budget.
    assert safety.scheduled_refusal(current, 1, 1 << 40) is None
