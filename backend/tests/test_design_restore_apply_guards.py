"""C6 S3b-2b restore apply: rechecks an ordinary apply never trips, exact-rowcount guards and the log lines."""

from __future__ import annotations

import dataclasses
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.models.design_quick import DesignRestoreRequest
from src.services import design_restore_apply_service as apply
from src.services.design_baseline_state_service import HISTORY_TRIGGER_PREFIX
from src.services.design_revision_service import TRIGGER_PREFIX, suspend_design_triggers
from src.services.design_snapshot_service import SnapshotError
from tests.restore_apply_helpers import (
    ADMIN,
    PROJECT,
    REQUEST,
    between_phases,
    drifted_review,
    input_hash,
    proposals,
    refused,
    restore_db,
    review,
    run_apply,
    scope,
    silent_form_rename,
    snapshot,
    sql,
    state,
)

pytestmark = pytest.mark.integration

TARGET_DRIFTS = {
    # The review's (project_id, target_id) FK cascades: a deleted target takes its review along.
    "deleted": (
        "snapshot_pin",
        "DELETE FROM design_quick_snapshot WHERE id=:id",
        (404, "RESTORE_REVIEW_NOT_FOUND"),
    ),
    "rehashed": (
        "snapshot_immutable",
        "UPDATE design_quick_snapshot SET content_hash='" + "e" * 64 + "' WHERE id=:id",
        (409, "RESTORE_REVIEW_STALE"),
    ),
}


def test_should_refuse_a_trigger_free_change_in_the_read_phase_before_any_writer(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    silent_form_rename(restore_db)
    writers: list[Any] = []
    monkeypatch.setattr(apply, "_write_phase", lambda *args, **kwargs: writers.append(args))
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")
    assert writers == []
    assert state(restore_db) == before


@pytest.mark.parametrize("field", ["logical_result_hash", "contract_digest"])
def test_should_refuse_a_rebuilt_plan_that_no_longer_matches_the_review(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    target, pinned = drifted_review(restore_db)
    build = apply.build_restore_plan
    monkeypatch.setattr(
        apply,
        "build_restore_plan",
        lambda *args, **kwargs: dataclasses.replace(build(*args, **kwargs), **{field: "0" * 64}),
    )
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")
    assert state(restore_db) == before


def test_should_refuse_a_same_size_proposal_set_swapped_between_the_phases(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    reviewed = proposals(restore_db, [{}], prefix="reviewed")
    target, pinned = drifted_review(restore_db)

    def swap() -> None:
        sql(restore_db, "UPDATE agent_operation SET approval_state='rejected' WHERE id=:id", id=reviewed[0])
        proposals(restore_db, [{}], prefix="swapped")

    recorded = between_phases(monkeypatch, restore_db, swap)

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")
    assert state(restore_db) == recorded[0]


@pytest.mark.parametrize("drift", sorted(TARGET_DRIFTS))
def test_should_refuse_a_target_that_changed_behind_its_guard_between_the_phases(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, drift: str
) -> None:
    """The quick-history guards normally forbid both; with the guard gone the writer still refuses before any write.

    A rehashed target fails the binding recheck (409). A deleted one takes its review along through the FK
    cascade, so the writer's review gate answers 404 before the binding recheck runs.
    """
    target, pinned = drifted_review(restore_db)
    guard, statement, outcome = TARGET_DRIFTS[drift]

    def change_target() -> None:
        sql(restore_db, f'DROP TRIGGER "{HISTORY_TRIGGER_PREFIX}quick_{guard}"')
        sql(restore_db, statement, id=target)

    recorded = between_phases(monkeypatch, restore_db, change_target)

    assert refused(restore_db, target, pinned) == outcome
    assert state(restore_db) == recorded[0]


def _drift_after_reinstall(monkeypatch: pytest.MonkeyPatch) -> None:
    reinstall = apply.reinstall_design_triggers

    def drifting(connection: Connection) -> None:
        reinstall(connection)
        connection.exec_driver_sql("CREATE INDEX ix_synthetic_unit_symbol ON unit(symbol)")

    monkeypatch.setattr(apply, "reinstall_design_triggers", drifting)


def test_should_refuse_schema_drift_left_after_the_trigger_reinstall(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = drifted_review(restore_db)
    _drift_after_reinstall(monkeypatch)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_SCHEMA_UNSUPPORTED")
    assert state(restore_db) == before


def test_should_roll_back_when_the_review_is_used_up_before_its_consume(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = drifted_review(restore_db)
    rotate = apply.rotate_project_design_identity

    def racing(session: Session, project_id: int) -> None:
        rotate(session, project_id)
        session.connection().exec_driver_sql(
            "UPDATE design_quick_review SET consumed_at=CURRENT_TIMESTAMP WHERE id=?", (pinned["id"],)
        )

    monkeypatch.setattr(apply, "rotate_project_design_identity", racing)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_UNUSABLE")
    assert state(restore_db) == before


def _commit_receipt(engine: Engine, target: str, input_digest: str) -> None:
    """A receipt another worker committed for the same (project, actor, request) between the two phases."""
    with engine.begin() as connection:
        connection.execute(
            insert(DesignRestoreRequest.__table__).values(
                project_id=PROJECT,
                actor_user_id=ADMIN[0],
                actor_username=ADMIN[1],
                request_id=REQUEST,
                input_hash=input_digest,
                committed_at=datetime(2026, 12, 3, 8, 0, 0),
                target_id=target,
                target_origin="scheduled",
                target_hash="a" * 64,
                protection_id="b" * 32,
                protection_hash="c" * 64,
                resulting_revision="synthetic-revision",
                retired_proposals=0,
                receipt_json='{"synthetic":true}',
            )
        )


def test_should_replay_a_request_committed_between_the_read_and_the_writer(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = drifted_review(restore_db)
    digest = input_hash(pinned["id"], pinned["token"], target)
    recorded = between_phases(monkeypatch, restore_db, lambda: _commit_receipt(restore_db, target, digest))

    replayed = run_apply(restore_db, target, pinned)

    assert (replayed["protection"]["id"], replayed["detail"]) == ("b" * 32, {"synthetic": True})
    assert state(restore_db) == recorded[0]


def test_should_refuse_a_request_id_taken_between_the_read_and_the_writer(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = drifted_review(restore_db)
    recorded = between_phases(monkeypatch, restore_db, lambda: _commit_receipt(restore_db, target, "d" * 64))

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REQUEST_CONFLICT")
    assert state(restore_db) == recorded[0]


def test_should_reauthorize_before_replaying_a_committed_request(restore_db: Engine) -> None:
    target, pinned = drifted_review(restore_db)
    run_apply(restore_db, target, pinned)
    sql(restore_db, 'UPDATE "user" SET is_admin=0 WHERE id=1')
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (403, "HTTP")
    assert state(restore_db) == before


def test_should_reauthorize_in_the_writer_before_replaying_a_request(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = drifted_review(restore_db)
    digest = input_hash(pinned["id"], pinned["token"], target)

    def commit_then_revoke() -> None:
        _commit_receipt(restore_db, target, digest)
        sql(restore_db, 'UPDATE "user" SET is_admin=0 WHERE id=1')

    recorded = between_phases(monkeypatch, restore_db, commit_then_revoke)

    assert refused(restore_db, target, pinned) == (403, "HTTP")
    assert state(restore_db) == recorded[0]


def test_should_pass_through_a_proposal_read_error_other_than_the_limit(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = drifted_review(restore_db)

    def failing(_session: Session, _project_id: int) -> tuple[int, ...]:
        raise SnapshotError("合成的提案读取失败", "SYNTHETIC_READ_FAILED", 500)

    monkeypatch.setattr(apply, "retirable_proposal_ids", failing)

    assert refused(restore_db, target, pinned) == (500, "SYNTHETIC_READ_FAILED")


def _update_missing(engine: Engine) -> None:
    with engine.connect() as connection:
        apply._update_each(connection, "UPDATE OR ABORT unit SET code=? WHERE id=?", [("ZZ", 999_999)])


def _delete_missing(engine: Engine) -> None:
    with engine.connect() as connection:
        apply._delete_rows(connection, {"unit": ()}, "unit", [999_999])


def _retire(engine: Engine, ids: list[int]) -> None:
    with Session(engine) as session:
        apply._retire_proposals(session, scope(session), ids, REQUEST)


GUARDED_STATEMENTS: dict[str, Callable[[Engine], None]] = {
    "update_missing_row": _update_missing,
    "delete_missing_row": _delete_missing,
    "retire_missing_proposal": lambda engine: _retire(engine, [999_999]),
    "retire_applied_proposal": lambda engine: _retire(
        engine, proposals(engine, [{"approval_state": "approved", "after_fingerprint": "f" * 64}])
    ),
}


@pytest.mark.parametrize("case", sorted(GUARDED_STATEMENTS))
def test_should_refuse_a_statement_that_does_not_touch_exactly_its_expected_rows(restore_db: Engine, case: str) -> None:
    with pytest.raises(SnapshotError) as caught:
        GUARDED_STATEMENTS[case](restore_db)

    assert (caught.value.status_code, caught.value.code) == (500, "RESTORE_APPLY_INVALID")


def test_should_abort_the_trigger_suspension_when_a_trigger_is_missing(restore_db: Engine) -> None:
    """A plain DROP TRIGGER, never IF EXISTS: a missing revision trigger has to fail the restore."""
    with pytest.raises(OperationalError, match="no such trigger"), restore_db.begin() as connection:
        connection.exec_driver_sql(f'DROP TRIGGER "{TRIGGER_PREFIX}visit_form_delete"')
        suspend_design_triggers(connection)


def _logged(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [
        record.getMessage() for record in caplog.records if record.name == apply.__name__ and record.levelno == level
    ]


def test_should_log_one_info_line_for_a_replay(restore_db: Engine, caplog: pytest.LogCaptureFixture) -> None:
    target, pinned = drifted_review(restore_db)
    run_apply(restore_db, target, pinned)

    with caplog.at_level(logging.INFO, logger=apply.__name__):
        caplog.clear()
        run_apply(restore_db, target, pinned)

    assert _logged(caplog, logging.INFO) == [f"Restore replay project_id={PROJECT} request_id={REQUEST}"]
    assert _logged(caplog, logging.ERROR) == []


def test_should_log_only_the_exception_type_for_an_uncoded_failure(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    target, pinned = drifted_review(restore_db)

    def broken(*_args: Any) -> None:
        raise RuntimeError(f"synthetic fault {pinned['token']}")

    monkeypatch.setattr(apply, "_park", broken)

    with caplog.at_level(logging.INFO, logger=apply.__name__):
        assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_FAILED")

    assert _logged(caplog, logging.ERROR) == [
        f"Restore apply failed project_id={PROJECT} actor_user_id={ADMIN[0]} exception=RuntimeError"
    ]


def test_should_log_one_error_line_for_an_unknown_outcome(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    target, pinned = drifted_review(restore_db)

    def failing_commit() -> None:
        raise OperationalError("COMMIT", {}, sqlite3.OperationalError("disk I/O error"))

    with Session(restore_db) as session, caplog.at_level(logging.INFO, logger=apply.__name__):
        monkeypatch.setattr(session, "commit", failing_commit)
        with pytest.raises(SnapshotError):
            run_apply(restore_db, target, pinned, session=session)

    assert _logged(caplog, logging.ERROR) == [
        f"Restore commit unconfirmed project_id={PROJECT} exception=OperationalError"
    ]


def test_should_log_one_error_line_with_the_code_for_a_coded_server_refusal(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    target, pinned = drifted_review(restore_db)
    _drift_after_reinstall(monkeypatch)

    with caplog.at_level(logging.INFO, logger=apply.__name__):
        assert refused(restore_db, target, pinned) == (500, "RESTORE_SCHEMA_UNSUPPORTED")

    assert _logged(caplog, logging.ERROR) == [
        f"Restore refused project_id={PROJECT} actor_user_id={ADMIN[0]} code=RESTORE_SCHEMA_UNSUPPORTED"
    ]


def test_should_not_log_an_error_for_a_client_refusal(restore_db: Engine, caplog: pytest.LogCaptureFixture) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    silent_form_rename(restore_db)

    with caplog.at_level(logging.INFO, logger=apply.__name__):
        assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")

    assert _logged(caplog, logging.ERROR) == []
