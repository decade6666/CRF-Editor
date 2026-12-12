"""Automatic quick units capture changed restorable content once and fail closed."""

from __future__ import annotations

import itertools
import logging
import sqlite3
import threading
import weakref
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.config import AppConfig
from src.services import design_quick_capture_service as capture
from src.services.design_baseline_state_service import c6_heavy_slot, project_history_removal
from src.services.design_snapshot_service import SnapshotError
from src.services.project_purge_service import reserve_project_history_purge
from tests.quick_capture_helpers import (
    BARE,
    NOW,
    PROJECT,
    RECYCLED,
    UNOWNED,
    QuickDb,
    before_writer,
    blob_encoded,
    bookkeeping,
    contend_first_writer,
    corrupt_encoded,
    current_design,
    current_encoded,
    dangle_owner,
    decode_row,
    delete_rows,
    execute,
    fail,
    insert_row,
    open_quick_engine,
    put_status,
    quick_db,
    relink_logo,
    rename_form,
    reorder_project,
    revision,
    rotate_identity,
    row_id,
    rows,
    run_unit,
    seqs,
    side_files,
    spy,
    status,
    stored_row,
    wrap,
)

pytestmark = pytest.mark.integration
OLD = NOW - timedelta(days=30)


def _late_clock() -> Any:
    ticks = itertools.chain([0.0], itertools.repeat(31.0))
    return lambda: next(ticks)


def _cached_failure(db: QuickDb) -> tuple[str, str]:
    """Old history, a verified anchor at an earlier revision and a cached failure at the current one."""
    insert_row(db, blob_encoded(10), created_at=OLD)
    anchor = insert_row(db, current_encoded(db), created_at=NOW - timedelta(days=1))
    rename_form(db, "表单B")
    tag = revision(db)
    put_status(db, failed_revision=tag, capture_status="failed_limit")
    return anchor, tag


@contextmanager
def _purge_reservation(db: QuickDb) -> Iterator[Any]:
    with Session(db.engine) as session, reserve_project_history_purge(session, PROJECT, AppConfig()) as files:
        yield files


def test_should_capture_an_initial_scheduled_snapshot_bound_to_the_current_revision(quick_db: QuickDb) -> None:
    tag = revision(quick_db)

    result = run_unit(quick_db)

    assert (result.capture_status, result.captured_seq, result.persisted) == ("captured", 1, True)
    assert rows(quick_db) == [(1, "scheduled", tag)]
    stored = stored_row(quick_db, 1)
    assert (stored["label"], stored["creator_name"], stored["creator_user_id"]) == ("自动快照", "system", None)
    assert stored["created_at"] == NOW
    state = status(quick_db)
    assert (state["capture_status"], state["last_checked_revision"], state["failed_revision"]) == (
        "captured",
        tag,
        None,
    )
    assert (state["checked_at"], state["last_captured_at"], state["cleanup_status"]) == (NOW, NOW, "cleanup_complete")


def test_should_store_the_complete_committed_graph_with_unplaced_legacy_and_layout_data(quick_db: QuickDb) -> None:
    expected = current_design(quick_db)

    run_unit(quick_db)

    design = decode_row(quick_db, 1)
    tables = design.to_dict()["tables"]
    assert design.content_hash == expected.content_hash
    assert {row["variable_name"] for row in tables["field_definition"]} == {"FIELD", "UNPLACED"}
    assert [row["variable_name"] for row in tables["field"]] == ["AGE"]
    assert tables["form"][0]["paper_orientation"] == "landscape"
    assert "_form" in tables["form"][0]["annotation_positions"]


def test_should_report_unchanged_without_recapturing_the_same_revision(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_unit(quick_db)
    captures = spy(monkeypatch, "capture_project_design")

    result = run_unit(quick_db, now=NOW + timedelta(minutes=5))

    assert result.capture_status == "unchanged"
    assert captures == []
    assert seqs(quick_db) == [1]
    assert status(quick_db)["checked_at"] == NOW + timedelta(minutes=5)


def test_should_capture_a_new_sequence_after_a_restorable_change(quick_db: QuickDb) -> None:
    run_unit(quick_db)
    rename_form(quick_db, "表单B")
    tag = revision(quick_db)

    result = run_unit(quick_db)

    assert (result.capture_status, result.captured_seq) == ("captured", 2)
    assert rows(quick_db)[-1] == (2, "scheduled", tag)


@pytest.mark.parametrize("change", [reorder_project, relink_logo], ids=["list-order", "logo-reference"])
def test_should_check_without_duplicating_non_restorable_changes(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, change: Any
) -> None:
    run_unit(quick_db)
    change(quick_db)
    tag = revision(quick_db)

    checked = run_unit(quick_db)
    captures = spy(monkeypatch, "capture_project_design")
    again = run_unit(quick_db)

    assert (checked.capture_status, again.capture_status) == ("checked", "unchanged")
    assert seqs(quick_db) == [1]
    assert status(quick_db)["last_checked_revision"] == tag
    assert captures == []


def test_should_dedup_a_return_to_the_latest_scheduled_content(quick_db: QuickDb) -> None:
    run_unit(quick_db)
    rename_form(quick_db, "临时名称")
    rename_form(quick_db, "表单A")

    result = run_unit(quick_db)

    assert result.capture_status == "checked"
    assert seqs(quick_db) == [1]


def test_should_recapture_after_explicit_deletion_without_reusing_a_sequence(quick_db: QuickDb) -> None:
    run_unit(quick_db)
    rename_form(quick_db, "表单B")
    run_unit(quick_db)
    delete_rows(quick_db, [row_id(quick_db, 2)])

    result = run_unit(quick_db)

    assert (result.capture_status, result.captured_seq) == ("captured", 3)
    assert seqs(quick_db) == [1, 3]


def test_should_order_latest_by_sequence_when_capture_clocks_move_backward(quick_db: QuickDb) -> None:
    run_unit(quick_db, now=NOW)
    rename_form(quick_db, "表单B")
    run_unit(quick_db, now=NOW - timedelta(days=1))
    rename_form(quick_db, "表单A")

    result = run_unit(quick_db, now=NOW - timedelta(days=2))

    assert (result.capture_status, result.captured_seq) == ("captured", 3)


def test_should_capture_scheduled_history_even_when_a_newer_protection_row_matches(quick_db: QuickDb) -> None:
    insert_row(quick_db, current_encoded(quick_db), origin="restore_protection")

    result = run_unit(quick_db)

    assert (result.capture_status, result.captured_seq) == ("captured", 2)
    assert [origin for _seq, origin, _tag in rows(quick_db)] == ["restore_protection", "scheduled"]


def test_should_recapture_and_resume_cleanup_when_the_latest_is_corrupt(quick_db: QuickDb) -> None:
    tag = revision(quick_db)
    insert_row(quick_db, corrupt_encoded(), created_at=OLD, source_revision=tag)
    put_status(quick_db, last_checked_revision=tag)

    result = run_unit(quick_db)

    assert (result.capture_status, result.captured_seq, result.deleted_rows) == ("captured", 2, 1)
    assert seqs(quick_db) == [2]
    assert status(quick_db)["cleanup_status"] == "cleanup_complete"


def test_should_suspend_cleanup_when_a_corrupt_latest_cannot_be_replaced(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    tag = revision(quick_db)
    insert_row(quick_db, current_encoded(quick_db), created_at=OLD)
    insert_row(quick_db, corrupt_encoded(), created_at=NOW - timedelta(days=20), source_revision=tag)
    put_status(quick_db, failed_revision=tag, capture_status="failed_limit")
    captures = spy(monkeypatch, "capture_project_design")

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        "failed_limit",
        "cleanup_suspended",
        "latest_unusable",
    )
    assert captures == []
    assert seqs(quick_db) == [1, 2]


@pytest.mark.parametrize(
    ("code", "status_code", "expected"),
    [("SNAPSHOT_LIMIT_EXCEEDED", 413, "failed_limit"), ("SNAPSHOT_INVALID", 422, "failed_invalid")],
)
def test_should_cache_current_design_failures_until_the_revision_changes(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, code: str, status_code: int, expected: str
) -> None:
    attempts = fail(monkeypatch, "encode_quick_design", SnapshotError("synthetic", code, status_code))
    first_tag = revision(quick_db)

    first = run_unit(quick_db)
    second = run_unit(quick_db)
    rename_form(quick_db, "表单B")
    third = run_unit(quick_db)

    assert [first.capture_status, second.capture_status, third.capture_status] == [expected] * 3
    assert len(attempts) == 2
    assert seqs(quick_db) == []
    assert status(quick_db)["failed_revision"] == revision(quick_db) != first_tag


def test_should_not_cache_code_drift_failures(quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> None:
    drift = SnapshotError("synthetic", "SNAPSHOT_SCHEMA_UNSUPPORTED", 409)
    attempts = fail(monkeypatch, "capture_project_design", drift)

    first = run_unit(quick_db)
    second = run_unit(quick_db)

    assert (first.capture_status, second.capture_status) == ("failed_internal", "failed_internal")
    assert len(attempts) == 2
    assert status(quick_db)["failed_revision"] is None


def test_should_delete_nothing_in_a_failing_unit_but_clean_in_cached_units(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, blob_encoded(11), created_at=NOW - timedelta(days=20))
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=10))
    rename_form(quick_db, "表单B")
    fail(monkeypatch, "encode_quick_design", SnapshotError("synthetic", "SNAPSHOT_LIMIT_EXCEEDED", 413))

    failing = run_unit(quick_db)
    retained = seqs(quick_db)
    cached = run_unit(quick_db)

    assert (failing.capture_status, failing.cleanup_status, failing.deleted_rows) == ("failed_limit", None, 0)
    assert retained == [1, 2, 3]
    assert (cached.capture_status, cached.cleanup_status, cached.deleted_rows) == (
        "failed_limit",
        "cleanup_complete",
        2,
    )
    assert seqs(quick_db) == [3]


def test_should_release_the_captured_design_before_recording_a_capture_failure(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_capture = capture.capture_project_design
    designs: list[Any] = []
    alive_at_record: list[bool] = []

    def tracked(session: Session, project_id: int) -> Any:
        design = real_capture(session, project_id)
        designs.append(weakref.ref(design))
        return design

    def failing_encode(_design: Any) -> Any:
        raise SnapshotError("synthetic", "SNAPSHOT_LIMIT_EXCEEDED", 413)

    def probe() -> None:
        # Checked without gc.collect(): a reference cycle keeping the design would also fail.
        alive_at_record.append(designs[0]() is not None)

    monkeypatch.setattr(capture, "capture_project_design", tracked)
    monkeypatch.setattr(capture, "encode_quick_design", failing_encode)
    before_writer(monkeypatch, 1, probe)

    result = run_unit(quick_db)

    assert (result.capture_status, result.persisted) == ("failed_limit", True)
    assert alive_at_record == [False]


@pytest.mark.parametrize("holder", [lambda: project_history_removal(PROJECT), c6_heavy_slot], ids=["lease", "slot"])
def test_should_skip_busy_admission_without_touching_the_database(quick_db: QuickDb, holder: Any) -> None:
    with holder():
        result = run_unit(quick_db)

    assert (result.capture_status, result.persisted) == ("skipped_busy", False)
    assert status(quick_db) is None
    assert seqs(quick_db) == []
    with project_history_removal(PROJECT), c6_heavy_slot():
        pass  # raises BASELINE_BUSY if the refused unit kept anything it had acquired


def test_should_propagate_admission_errors_other_than_busy(quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_lease(_project_id: int) -> Any:
        raise SnapshotError("synthetic", "SNAPSHOT_INVALID", 422)

    monkeypatch.setattr(capture, "project_history_access", broken_lease)

    with pytest.raises(SnapshotError):
        run_unit(quick_db)
    assert status(quick_db) is None


def test_should_skip_a_locked_writer_without_persisting_then_retry(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    contended = contend_first_writer(monkeypatch, quick_db)
    short = open_quick_engine(quick_db.path, busy_ms=50)
    try:
        busy = run_unit(quick_db, engine=short)
    finally:
        short.dispose()
    unrecorded = status(quick_db)
    monkeypatch.undo()

    retried = run_unit(quick_db)

    assert contended == ["locked"]
    assert (busy.capture_status, busy.persisted) == ("skipped_busy", False)
    assert unrecorded is None
    assert retried.capture_status == "captured"


@pytest.mark.parametrize("change", ["design", "recycle", "owner", "rotation"])
def test_should_skip_state_changed_between_read_and_publish(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    actions = {
        "design": lambda: rename_form(quick_db, "并发修改"),
        "recycle": lambda: execute(quick_db, "UPDATE project SET deleted_at=:at WHERE id=:id", at=NOW, id=PROJECT),
        "owner": lambda: execute(quick_db, "UPDATE project SET owner_id=1 WHERE id=:id", id=PROJECT),
        "rotation": lambda: rotate_identity(quick_db),
    }
    wrap(monkeypatch, "encode_quick_design", lambda *_args: actions[change]())

    result = run_unit(quick_db)

    assert (result.capture_status, result.persisted) == ("skipped_changed", True)
    assert seqs(quick_db) == []
    state = status(quick_db)
    assert (state["capture_status"], state["last_checked_revision"], state["cleanup_status"]) == (
        "skipped_changed",
        None,
        None,
    )


def test_should_publish_on_the_next_unit_after_a_skipped_change(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrap(monkeypatch, "encode_quick_design", lambda *_args: rename_form(quick_db, "并发修改"))
    run_unit(quick_db)
    monkeypatch.undo()

    result = run_unit(quick_db)

    assert (result.capture_status, result.captured_seq) == ("captured", 1)
    assert rows(quick_db)[0][2] == revision(quick_db)


def test_should_not_publish_when_the_latest_scheduled_row_changes_between_phases(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_unit(quick_db)
    rename_form(quick_db, "表单B")
    first = row_id(quick_db, 1)
    wrap(monkeypatch, "encode_quick_design", lambda *_args: delete_rows(quick_db, [first]))

    result = run_unit(quick_db)

    assert result.capture_status == "skipped_changed"
    assert seqs(quick_db) == []


def test_should_write_nothing_when_the_project_is_purged_between_phases(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrap(monkeypatch, "encode_quick_design", lambda *_args: execute(quick_db, "DELETE FROM project WHERE id=14"))

    result = run_unit(quick_db, BARE)

    assert (result.capture_status, result.persisted, result.absent) == (None, False, True)
    assert status(quick_db, BARE) is None


def test_should_capture_one_coherent_snapshot_despite_a_concurrent_commit(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    def commit_once(_tag: str, *_args: Any) -> None:
        if len(revisions) == 1:
            rename_form(quick_db, "并发修改")

    revisions = wrap(monkeypatch, "read_design_revision", commit_once)
    names: list[str] = []
    wrap(
        monkeypatch,
        "encode_quick_design",
        lambda _encoded, design: names.append(design.to_dict()["tables"]["form"][0]["name"]),
    )

    result = run_unit(quick_db)

    assert names == ["表单A"]
    assert result.capture_status == "skipped_changed"
    assert seqs(quick_db) == []


def test_should_publish_once_when_two_units_bypass_process_local_admission(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(capture, "project_history_access", lambda _project_id: nullcontext())
    monkeypatch.setattr(capture, "c6_heavy_slot", nullcontext)
    entered, release = threading.Event(), threading.Event()

    def hold_late_unit(*_args: Any) -> None:
        if threading.current_thread().name == "late-unit":
            entered.set()
            release.wait(10)

    wrap(monkeypatch, "encode_quick_design", hold_late_unit)
    results: dict[str, Any] = {}
    late = threading.Thread(target=lambda: results.update(late=run_unit(quick_db)), name="late-unit")
    late.start()
    assert entered.wait(10)

    results["early"] = run_unit(quick_db)
    release.set()
    late.join(10)

    assert (results["early"].capture_status, results["late"].capture_status) == ("captured", "skipped_changed")
    assert seqs(quick_db) == [1]


def test_should_honor_the_failure_cache_after_restart(quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> None:
    run_unit(quick_db)
    rename_form(quick_db, "表单B")
    attempts = fail(monkeypatch, "encode_quick_design", SnapshotError("synthetic", "SNAPSHOT_INVALID", 422))
    run_unit(quick_db)
    restarted = open_quick_engine(quick_db.path)
    try:
        cached = run_unit(quick_db, engine=restarted)
    finally:
        restarted.dispose()

    assert cached.capture_status == "failed_invalid"
    assert len(attempts) == 1
    assert seqs(quick_db) == [1]


def test_should_not_duplicate_history_after_restart(quick_db: QuickDb) -> None:
    run_unit(quick_db)
    restarted = open_quick_engine(quick_db.path)
    try:
        result = run_unit(quick_db, engine=restarted)
    finally:
        restarted.dispose()

    assert result.capture_status == "unchanged"
    assert seqs(quick_db) == [1]


@pytest.mark.parametrize(
    ("project_id", "prepare", "expected", "restore"),
    [
        (RECYCLED, None, "skipped_recycled", "UPDATE project SET deleted_at=NULL WHERE id=:id"),
        (UNOWNED, None, "skipped_unowned", "UPDATE project SET owner_id=2 WHERE id=:id"),
        (UNOWNED, dangle_owner, "skipped_unowned", "UPDATE project SET owner_id=2 WHERE id=:id"),
    ],
    ids=["recycled", "null-owner", "missing-owner"],
)
def test_should_skip_inactive_lifecycles_and_resume_after_restoration(
    quick_db: QuickDb, project_id: int, prepare: Any, expected: str, restore: str
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD, project_id=project_id)
    if prepare is not None:
        prepare(quick_db, project_id)

    skipped = run_unit(quick_db, project_id)
    retained = seqs(quick_db, project_id)
    execute(quick_db, restore, id=project_id)
    resumed = run_unit(quick_db, project_id)

    assert (skipped.capture_status, skipped.cleanup_status, skipped.persisted) == (expected, None, True)
    assert retained == [1]
    assert (resumed.capture_status, resumed.deleted_rows) == ("captured", 1)
    assert seqs(quick_db, project_id) == [2]


def test_should_not_publish_after_the_cooperative_deadline(quick_db: QuickDb) -> None:
    result = run_unit(quick_db, clock=_late_clock())

    assert (result.capture_status, result.persisted) == ("deadline_exceeded", True)
    assert seqs(quick_db) == []
    assert status(quick_db)["capture_status"] == "deadline_exceeded"


def test_should_keep_a_cached_failure_when_the_deadline_expires(quick_db: QuickDb) -> None:
    tag = revision(quick_db)
    put_status(quick_db, failed_revision=tag, capture_status="failed_invalid")

    result = run_unit(quick_db, clock=_late_clock())

    assert (result.capture_status, result.cleanup_reason) == ("failed_invalid", "deadline_exceeded")
    state = status(quick_db)
    assert (state["capture_status"], state["failed_revision"], state["cleanup_reason"]) == (
        "failed_invalid",
        tag,
        "deadline_exceeded",
    )


def test_should_not_publish_when_the_deadline_passes_after_encoding(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    encodes = spy(monkeypatch, "encode_quick_design")
    ticks = itertools.chain([0.0, 0.0], itertools.repeat(31.0))

    result = run_unit(quick_db, clock=lambda: next(ticks))

    assert len(encodes) == 1
    assert (result.capture_status, result.cleanup_reason, result.persisted) == (
        "deadline_exceeded",
        "deadline_exceeded",
        True,
    )
    assert seqs(quick_db) == []
    assert status(quick_db)["capture_status"] == "deadline_exceeded"


def test_should_stop_before_publishing_without_writing(quick_db: QuickDb) -> None:
    stop = threading.Event()
    stop.set()

    result = run_unit(quick_db, stop=stop)

    assert (result.stopped, result.persisted, result.capture_status) == (True, False, None)
    assert status(quick_db) is None
    assert seqs(quick_db) == []


@pytest.mark.parametrize(
    ("phase", "captured"),
    [("decode_stored_quick_design", 0), ("encode_quick_design", 1)],
    ids=["after-verification", "after-encoding"],
)
def test_should_stop_between_phases_without_publishing_or_recording(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, phase: str, captured: int
) -> None:
    run_unit(quick_db)
    rename_form(quick_db, "表单B")
    before = status(quick_db)
    stop = threading.Event()
    wrap(monkeypatch, phase, lambda *_args: stop.set())
    captures = spy(monkeypatch, "capture_project_design")

    result = run_unit(quick_db, stop=stop, now=NOW + timedelta(minutes=5))

    assert (result.stopped, result.persisted, result.capture_status) == (True, False, None)
    assert len(captures) == captured
    assert seqs(quick_db) == [1]
    assert status(quick_db) == before


def test_should_stop_instead_of_recording_a_lifecycle_skip(quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    wrap(monkeypatch, "project_lifecycle", lambda *_args: stop.set())

    result = run_unit(quick_db, RECYCLED, stop=stop)

    assert (result.stopped, result.persisted, result.capture_status) == (True, False, None)
    assert status(quick_db, RECYCLED) is None


def test_should_fail_storage_on_low_space_without_insert_or_delete(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)

    result = run_unit(quick_db, free_bytes=lambda _session: capture.MIN_FREE_BYTES - 1)

    assert (result.capture_status, result.deleted_rows) == ("failed_storage", 0)
    assert seqs(quick_db) == [1]
    assert status(quick_db)["failed_revision"] is None


def test_should_fail_storage_when_free_space_cannot_be_measured(quick_db: QuickDb) -> None:
    def unavailable(_session: Session) -> int:
        raise OSError("synthetic statvfs failure")

    result = run_unit(quick_db, free_bytes=unavailable)

    assert result.capture_status == "failed_storage"
    assert seqs(quick_db) == []


def test_should_keep_every_row_when_the_publish_transaction_fails(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    fail(monkeypatch, "delete_quick_snapshots", RuntimeError("synthetic"))

    result = run_unit(quick_db)

    assert (result.capture_status, result.persisted) == ("failed_internal", True)
    assert seqs(quick_db) == [1]
    assert status(quick_db)["capture_status"] == "failed_internal"


def test_should_record_a_storage_failure_when_commit_fails(quick_db: QuickDb) -> None:
    class FailingCommit(Session):
        failures = 1

        def commit(self) -> None:
            if FailingCommit.failures:
                FailingCommit.failures -= 1
                raise sqlite3.OperationalError("disk I/O error")
            super().commit()

    result = run_unit(quick_db, session_class=FailingCommit)

    assert (result.capture_status, result.persisted) == ("failed_storage", True)
    assert seqs(quick_db) == []


def test_should_not_relabel_a_committed_capture_after_a_commit_exception(quick_db: QuickDb) -> None:
    class CommitThenRaise(Session):
        raised = False

        def commit(self) -> None:
            super().commit()
            if not CommitThenRaise.raised:
                CommitThenRaise.raised = True
                raise sqlite3.OperationalError("disk I/O error")

    result = run_unit(quick_db, session_class=CommitThenRaise)

    assert (result.capture_status, result.persisted) == ("failed_storage", False)
    assert seqs(quick_db) == [1]
    assert status(quick_db)["capture_status"] == "captured"


def test_should_log_and_continue_when_the_failure_record_cannot_be_written(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    class BrokenCommit(Session):
        def commit(self) -> None:
            raise sqlite3.OperationalError("disk I/O error")

    caplog.set_level(logging.WARNING, logger=capture.__name__)

    result = run_unit(quick_db, session_class=BrokenCommit)

    assert (result.capture_status, result.persisted) == ("failed_storage", False)
    assert (seqs(quick_db), status(quick_db)) == ([], None)
    assert any("status not recorded" in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("interference", ["stop", "purge"])
def test_should_skip_the_failure_record_when_stopping_or_purged(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, interference: str
) -> None:
    stop = threading.Event()

    def failing_encode(*_args: Any) -> None:
        if interference == "stop":
            stop.set()
        else:
            execute(quick_db, "DELETE FROM project WHERE id=:id", id=BARE)
        raise SnapshotError("synthetic", "SNAPSHOT_INVALID", 422)

    monkeypatch.setattr(capture, "encode_quick_design", failing_encode)
    caplog.set_level(logging.WARNING, logger=capture.__name__)

    result = run_unit(quick_db, BARE, stop=stop)

    assert (result.capture_status, result.persisted) == ("failed_invalid", False)
    assert status(quick_db, BARE) is None
    assert not any("status not recorded" in record.getMessage() for record in caplog.records)


def test_should_report_absent_without_writing_when_the_project_is_missing(quick_db: QuickDb) -> None:
    result = run_unit(quick_db, 999)

    assert (result.absent, result.persisted, result.capture_status) == (True, False, None)
    assert status(quick_db, 999) is None


@pytest.mark.parametrize(
    ("error", "expected", "persisted"),
    [
        (RuntimeError("synthetic"), "failed_internal", True),
        (SnapshotError("synthetic", "SNAPSHOT_INVALID", 422), "failed_internal", True),
        (sqlite3.OperationalError("database is locked"), "skipped_busy", False),
        (sqlite3.OperationalError("disk I/O error"), "failed_storage", True),
    ],
    ids=["internal", "content-code", "busy", "storage"],
)
def test_should_map_read_phase_failures_without_caching_or_deleting(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, error: Exception, expected: str, persisted: bool
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    fail(monkeypatch, "read_design_revision", error)

    result = run_unit(quick_db)

    assert (result.capture_status, result.persisted, result.deleted_rows) == (expected, persisted, 0)
    assert seqs(quick_db) == [1]
    state = status(quick_db)
    assert (state["capture_status"], state["failed_revision"]) == (expected if persisted else None, None)


def test_should_skip_a_busy_standalone_writer_without_recording(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    before = status(quick_db)
    contended = contend_first_writer(monkeypatch, quick_db)
    short = open_quick_engine(quick_db.path, busy_ms=50)
    try:
        result = run_unit(quick_db, engine=short)
    finally:
        short.dispose()

    assert contended == ["locked"]
    assert (result.capture_status, result.persisted) == ("skipped_busy", False)
    assert status(quick_db) == before
    assert seqs(quick_db) == [1, 2]


def test_should_measure_free_space_on_the_database_volume(quick_db: QuickDb) -> None:
    with Session(quick_db.engine) as session:
        assert capture.database_free_bytes(session) > 0


def test_should_refuse_to_measure_free_space_without_a_database_file() -> None:
    engine = create_engine("sqlite://")
    try:
        with Session(engine) as session, pytest.raises(OSError):
            capture.database_free_bytes(session)
    finally:
        engine.dispose()


@pytest.mark.parametrize("cached", [False, True], ids=["unchanged", "cached-failure"])
def test_should_keep_the_capture_decision_when_standalone_cleanup_fails(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, cached: bool
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    if cached:
        rename_form(quick_db, "表单B")
        put_status(quick_db, failed_revision=revision(quick_db), capture_status="failed_limit")
    tag = revision(quick_db)
    fail(monkeypatch, "delete_quick_snapshots", RuntimeError("synthetic"))

    result = run_unit(quick_db)

    expected = "failed_limit" if cached else "unchanged"
    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (expected, None, "cleanup_failed")
    state = status(quick_db)
    assert (state["capture_status"], state["cleanup_reason"]) == (expected, "cleanup_failed")
    assert state["failed_revision" if cached else "last_checked_revision"] == tag
    assert seqs(quick_db) == [1, 2]


def test_should_not_record_a_standalone_cleanup_failure_after_the_latest_moves(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    anchor = insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    fail(monkeypatch, "delete_quick_snapshots", RuntimeError("synthetic"))
    moved: list[Any] = []

    def move_latest() -> None:
        delete_rows(quick_db, [anchor])
        moved.append(status(quick_db))

    before_writer(monkeypatch, 2, move_latest)

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_reason, result.persisted) == ("unchanged", "cleanup_failed", False)
    assert status(quick_db) == moved[0]
    assert seqs(quick_db) == [1]


def test_should_delete_nothing_when_the_anchor_changes_before_standalone_cleanup(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    anchor = insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=1))
    wrap(monkeypatch, "decode_stored_quick_design", lambda *_args: delete_rows(quick_db, [anchor]))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason) == (
        "skipped_changed",
        None,
        "changed",
    )
    assert seqs(quick_db) == [1]


def test_should_keep_a_cached_failure_when_the_anchor_changes_before_cleanup(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    anchor, tag = _cached_failure(quick_db)
    wrap(monkeypatch, "decode_stored_quick_design", lambda *_args: delete_rows(quick_db, [anchor]))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_status, result.cleanup_reason, result.deleted_rows) == (
        "failed_limit",
        None,
        "changed",
        0,
    )
    state = status(quick_db)
    assert (state["capture_status"], state["cleanup_reason"], state["failed_revision"]) == (
        "failed_limit",
        "changed",
        tag,
    )
    assert seqs(quick_db) == [1]


def test_should_mark_a_cached_unit_changed_when_the_revision_moves_before_cleanup(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    _anchor, tag = _cached_failure(quick_db)
    wrap(monkeypatch, "decode_stored_quick_design", lambda *_args: rename_form(quick_db, "表单C"))

    result = run_unit(quick_db)

    assert (result.capture_status, result.cleanup_reason, result.deleted_rows) == ("skipped_changed", "changed", 0)
    state = status(quick_db)
    assert (state["capture_status"], state["cleanup_reason"], state["failed_revision"]) == (
        "skipped_changed",
        "changed",
        tag,
    )
    assert seqs(quick_db) == [1, 2]


@pytest.mark.parametrize(
    "remove", [lambda _db: project_history_removal(PROJECT), _purge_reservation], ids=["explicit-delete", "purge"]
)
def test_should_make_history_removal_busy_while_a_unit_runs(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, remove: Any
) -> None:
    outcomes: list[str] = []

    def probe(*_args: Any) -> None:
        try:
            with remove(quick_db):
                outcomes.append("acquired")
        except SnapshotError as error:
            outcomes.append(error.code)

    wrap(monkeypatch, "encode_quick_design", probe)

    run_unit(quick_db)

    assert outcomes == ["BASELINE_BUSY"]


def test_should_preserve_design_revision_agent_fingerprint_and_files(quick_db: QuickDb) -> None:
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "表单B")
    before = bookkeeping(quick_db), side_files(quick_db)

    result = run_unit(quick_db)

    assert (result.capture_status, result.deleted_rows) == ("captured", 1)
    assert (bookkeeping(quick_db), side_files(quick_db)) == before


def test_should_log_identifiers_and_codes_without_design_content(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    rename_form(quick_db, "PRIVATE-DESIGN-MARKER")
    caplog.set_level(logging.DEBUG, logger=capture.__name__)

    result = run_unit(quick_db)

    messages = [record.getMessage() for record in caplog.records]
    assert result.capture_status == "captured"
    assert any("captured" in message and f"project_id={PROJECT}" in message for message in messages)
    assert not any("PRIVATE-DESIGN-MARKER" in message for message in messages)


def test_should_log_captures_at_info_and_routine_unchanged_units_at_debug(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=capture.__name__)

    run_unit(quick_db)
    captured_levels = {record.levelno for record in caplog.records if record.name == capture.__name__}
    caplog.clear()
    unchanged = run_unit(quick_db)

    assert captured_levels == {logging.INFO}
    assert unchanged.capture_status == "unchanged"
    assert {record.levelno for record in caplog.records if record.name == capture.__name__} == {logging.DEBUG}


def test_should_open_and_close_its_own_sessions(quick_db: QuickDb) -> None:
    opened: list[Session] = []

    class Tracking(Session):
        closed = False

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            opened.append(self)

        def close(self) -> None:
            self.closed = True
            super().close()

    run_unit(quick_db, session_class=Tracking)

    assert opened and all(session.closed for session in opened)
